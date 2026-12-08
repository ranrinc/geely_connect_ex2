"""Config flow for Geely (international).

Multi-step setup:
  1. user enters email + country code → cidpsso captcha + OTP send
  2. user types the 6-digit code → cidpsso login → token
  3. (auto) list_vehicles → if multiple unconfigured vehicles, user picks one
  4. (auto) provision per-device mTLS cert → store paths in ConfigEntry data

Each VIN gets its own ConfigEntry (unique_id = email:vin). The flow can
be re-run to add additional vehicles on the same account; already-
configured VINs are filtered out of the picker.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow, FlowResult
from homeassistant.helpers import entity_registry as er

from . import api as geely_api
from .const import (
    CONF_BATTERY_KWH,
    CONF_EXTERIOR_TEMP_OFFSET,
    CONF_FULL_EXPOSURE,
    CONF_PLATFORM,
    CONF_REGION,
    DEFAULT_COUNTRY_CODE,
    DEFAULT_PLATFORM,
    DEFAULT_REGION,
    PLATFORM_LABELS,
    LOCAL_KEY_REGIONS,
    UNSUPPORTED_REGIONS,
    region_config,
    resolve_vehicle_region,
    DEFAULT_POLL_MODE,
    DEFAULT_PRESSURE_UNIT,
    POLL_MODES,
    PRESSURE_UNITS,
    COUNTRY_CHOICES,
    CONF_CERT_PATH,
    CONF_CIDPSSO_TOKEN,
    CONF_COUNTRY_CODE,
    CONF_DEVICE_ID,
    CONF_DEVICE_IDFA,
    CONF_DEVICE_IDFV,
    CONF_EMAIL,
    CONF_KEY_PATH,
    CONF_LEGACY_CERT_PATHS,
    CONF_POLL_MODE,
    CONF_PRESSURE_UNIT,
    CONF_USER_ID,
    CONF_VEHICLE_NICKNAME,
    CONF_VIN,
    DOMAIN,
)
from .helpers import (
    legacy_material_dirs,
    quote_failure,
    vehicle_metadata,
)
from .region_keys import LocalRegionKeysError, load_region_backend

_LOGGER = logging.getLogger(__name__)


# SECURITY: the VIN and user_id are taken from the Geely backend's JSON and
# then flow into filesystem paths (cert/key/pin storage) and into the hand-built
# raw HTTP request line. Without validation a malicious or compromised backend
# could return a VIN like "../../config/..." (path traversal / arbitrary file
# write) or one containing CR/LF (HTTP request-line injection). We accept only
# conservative identifier characters and reject anything else.
# \Z, not $: in Python `$` also matches immediately before a trailing newline,
# so "L6T...\n" satisfied `^[A-Za-z0-9]{8,20}$` and passed this gate. The
# transport's CR/LF guard caught it downstream, but this is meant to be the
# first line of defence, not the second.
_VIN_RE = re.compile(r"\A[A-Za-z0-9]{8,20}\Z")
_USER_ID_RE = re.compile(r"\A[A-Za-z0-9._-]{1,64}\Z")

# Unique-id suffixes of the four tire-pressure sensors. Mirrors sensor.py,
# kept here so the options flow does not import a platform module. The unit
# codes ARE Home Assistant's pressure strings, so no translation is needed.
_TIRE_UNIQUE_ID_KEYS = (
    "tire_pressure_fl", "tire_pressure_fr", "tire_pressure_rl", "tire_pressure_rr",
)


def _valid_vin(vin: Any) -> bool:
    return isinstance(vin, str) and bool(_VIN_RE.match(vin))


def _normalized_vin(vin: Any) -> Any:
    """Compare valid identifiers case-insensitively without sanitizing bad input."""
    return vin.upper() if _valid_vin(vin) else vin


def _valid_user_id(uid: Any) -> bool:
    return isinstance(uid, str) and bool(_USER_ID_RE.match(uid))


class _LegacyProvisionError(Exception):
    """Carries the abort reason a failed legacy provisioning should show."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _storage_paths(hass, vin: str) -> tuple[str, str]:
    if not _valid_vin(vin):
        raise ValueError("refusing to build storage path for invalid VIN")
    base = os.path.join(hass.config.path(".storage"), DOMAIN, vin)
    return os.path.join(base, "cert.pem"), os.path.join(base, "key.pem")


def _already_configured_vins(hass) -> set[str]:
    return {
        e.data.get(CONF_VIN) for e in hass.config_entries.async_entries(DOMAIN)
        if e.data.get(CONF_VIN)
    }


def _picker_choices(cars: list[tuple[str, str, dict]]) -> tuple[dict[str, str], dict[str, dict]]:
    """The vehicle picker's options, and the car each one picks.

    `cars` holds (VIN, name, record) for each car offered. The picker shows
    only at setup, re-authentication and reconfigure, so it takes the more
    private form: a car is labelled by its name and the last four characters
    of its VIN, as the entry title is, and by as much more of the VIN as
    tells two cars apart where they would otherwise read the same. The
    values are opaque keys, so no VIN goes to the browser as one; the flow
    keeps the map, so a submit picks the car the form showed. A VIN listed
    twice - a re-authentication can read the car in both garages - is
    offered once and picks its first record, as the VIN-keyed options did.
    """
    seen: set[str] = set()
    unique = []
    for car in cars:
        if car[0] not in seen:
            seen.add(car[0])
            unique.append(car)
    cars = unique
    tails = [4] * len(cars)

    def labels() -> list[str]:
        return [f"{name} ({vin[-tails[i]:]})" for i, (vin, name, _) in enumerate(cars)]

    while True:
        shown, grown = labels(), False
        for i, (vin, _, _) in enumerate(cars):
            if tails[i] < len(vin) and any(
                    j != i and shown[j] == shown[i] for j in range(len(cars))):
                tails[i] += 1
                grown = True
        if not grown:
            break
    keys = [str(n) for n in range(1, len(cars) + 1)]
    return dict(zip(keys, labels())), {key: record for key, (_, _, record) in zip(keys, cars)}

class GeelyIntlConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Geely (international)."""

    VERSION = 6

    def __init__(self) -> None:
        self._email: str | None = None
        self._country_code: str = ""
        self._pressure_unit: str = DEFAULT_PRESSURE_UNIT
        self._poll_mode: str = DEFAULT_POLL_MODE
        self._cidpsso_token: str | None = None
        self._user_id: str | None = None
        # The one-time code the last login sent, and the VINs the account's
        # garage listed: what without_secrets() hides besides the above.
        self._otp: str | None = None
        self._vins: list[str] = []
        self._vehicles: list[dict] = []
        # The picker's opaque keys and the car each one stands for, as the
        # form last showed them (_picker_choices).
        self._offered: dict[str, dict] = {}
        self._idfa: str | None = None
        self._idfv: str | None = None
        # Zeekr-platform flow state.
        self._platform_default: str | None = None
        # verify a derived x-vin against the gateway before storing it.
        # Set when this flow is a re-auth. We update the existing entry's
        # token instead of creating a new one in that case.
        self._reauth_entry: config_entries.ConfigEntry | None = None

    def without_secrets(self, text: Any) -> str:
        """`text` with what this flow sent or was handed taken out
        (hide_values), for a log line that quotes an error or an answer.

        The form shows a translation key, never the text, so the log is
        where a value could go: the address and the one-time code a sign-in
        sends, the session token and user id the original platform's login
        hands back, the install fingerprint each of its calls carries, the
        VINs the garage listed and the VIN of the entry being
        re-authenticated - its car may be in neither garage the flow read -
        and the new platform's session tokens with what its logged-in
        client hides itself. The VINs in any case (AnyCase): the flow takes
        one that differs only in letter case for the same car. Not that
        platform's password: it goes out RSA-encrypted, so no answer can
        repeat it, and masking it wherever it stood in other words would
        point at a password that is a common word."""
        entry_vin = (self._reauth_entry.data.get(CONF_VIN)
                     if self._reauth_entry is not None else None)
        vins = [geely_api.AnyCase(vin) for vin in (*self._vins, entry_vin) if vin]
        return geely_api.hide_values(str(text), (
            self._email, self._otp, self._cidpsso_token, self._user_id,
            self._idfa, self._idfv, *vins,
        ))

    # ---- Step 0: which backend? ----

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """HA entry point for a brand-new entry.

        The legacy backend remains the default; the form carries a platform
        field (see async_step_legacy) so accounts on the new Geely EM app
        platform can route to the zeekr flow without leaving setup.
        """
        return await self.async_step_legacy(user_input)

    async def async_step_platform(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Backend picker (Reconfigure): an existing entry's platform is
        already known, but a legacy entry can be migrated to the new platform
        in place (the zeekr reauth branch re-stamps the entry)."""
        if user_input is not None:
            return await self.async_step_legacy()
        return self.async_show_form(
            step_id="platform",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_PLATFORM,
                    default=self._platform_default or DEFAULT_PLATFORM,
                ): vol.In(PLATFORM_LABELS),
            }),
        )

    # ---- Step 1 (legacy): email + send OTP ----

    async def async_step_legacy(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._email = user_input[CONF_EMAIL].strip()
            self._country_code = user_input[CONF_COUNTRY_CODE].strip().upper()
            self._pressure_unit = user_input.get(CONF_PRESSURE_UNIT, DEFAULT_PRESSURE_UNIT)
            self._poll_mode = user_input.get(CONF_POLL_MODE, DEFAULT_POLL_MODE)
            # Reuse the install's fingerprint on re-auth so the server
            # doesn't see this as a new device on every refresh.
            if self._reauth_entry is not None:
                self._idfa = self._reauth_entry.data.get(CONF_DEVICE_IDFA)
                self._idfv = self._reauth_entry.data.get(CONF_DEVICE_IDFV)
            if not self._idfa or not self._idfv:
                self._idfa, self._idfv = geely_api.make_install_fingerprint()
            try:
                resp = await self.hass.async_add_executor_job(
                    lambda: geely_api.cidpsso_send_otp(
                        self._email, self._country_code,
                        idfa=self._idfa, idfv=self._idfv,
                    )
                )
            except geely_api.GeelyCaptchaUnreachableError as e:
                # Issue #5: a generic "try again in a minute" on a
                # network-level failure sent users into a useless retry loop.
                # No traceback, here or below: it printed the error whole.
                # The class, the hops and the scrubbed words are what a
                # report needs (quote_failure).
                quote_failure(_LOGGER, self, e, "send-otp")
                errors["base"] = "captcha_unreachable"
            except Exception as e:  # noqa: BLE001 - logged, shown as a key
                quote_failure(_LOGGER, self, e, "send-otp")
                errors["base"] = "send_code_failed"
            else:
                if resp.get("code") and resp.get("code") != 10000000:
                    _LOGGER.warning("OTP send response: %s",
                                    self.without_secrets(geely_api.redact(resp)))
                    errors["base"] = "send_code_failed"
                else:
                    return await self.async_step_code()

        # Pre-fill the form. Home Assistant does not carry submitted values
        # across an error re-render, and the captcha solver behind the OTP send
        # is ~85% accurate, so retyping the address on every retry is the
        # normal case rather than the exception.
        defaults: dict[str, Any] = {}
        if self._email:
            defaults[CONF_EMAIL] = self._email
        if self._country_code:
            defaults[CONF_COUNTRY_CODE] = self._country_code
        if self._reauth_entry is not None:
            defaults.setdefault(CONF_EMAIL, self._reauth_entry.data.get(CONF_EMAIL, ""))
            defaults.setdefault(CONF_COUNTRY_CODE, self._reauth_entry.data.get(CONF_COUNTRY_CODE, ""))
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_PLATFORM, default=DEFAULT_PLATFORM): vol.In(PLATFORM_LABELS),
                vol.Required(CONF_EMAIL, default=defaults.get(CONF_EMAIL, "")): str,
                vol.Required(
                    CONF_COUNTRY_CODE,
                    default=defaults.get(CONF_COUNTRY_CODE) or DEFAULT_COUNTRY_CODE,
                ): vol.In(COUNTRY_CHOICES),
                vol.Required(CONF_PRESSURE_UNIT, default=DEFAULT_PRESSURE_UNIT): vol.In(PRESSURE_UNITS),
                vol.Required(CONF_POLL_MODE, default=DEFAULT_POLL_MODE): vol.In(POLL_MODES),
            }),
            errors=errors,
        )

    # ---- Step 2: enter OTP, login, fetch vehicles, provision cert ----

    async def async_step_code(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._otp = user_input["code"]
            try:
                login_resp = await self.hass.async_add_executor_job(
                    lambda: geely_api.cidpsso_login(
                        self._email, user_input["code"], self._country_code,
                        idfa=self._idfa, idfv=self._idfv,
                    )
                )
            except Exception as e:  # noqa: BLE001 - logged, shown as a key
                quote_failure(_LOGGER, self, e, "login")
                errors["code"] = "invalid_code"
            else:
                if login_resp.get("code") != 10000000:
                    _LOGGER.warning("login resp: %s",
                                    self.without_secrets(geely_api.redact(login_resp)))
                    errors["code"] = "invalid_code"
                else:
                    data = login_resp.get("data") or {}
                    self._cidpsso_token = data.get("token")
                    self._user_id = data.get("userId") or data.get("id")
                    if not self._cidpsso_token or not self._user_id:
                        errors["base"] = "unknown"
                    elif not _valid_user_id(self._user_id):
                        # SECURITY: user_id is interpolated into request paths;
                        # reject anything outside a strict identifier charset.
                        _LOGGER.error("server returned a malformed user_id; aborting")
                        errors["base"] = "unknown"
                    else:
                        # Fetch vehicles, drop ones already configured. Only keep
                        # entries whose VIN passes strict validation (SECURITY:
                        # the VIN reaches the filesystem and the raw request line).
                        try:
                            all_v_raw = await self.hass.async_add_executor_job(
                                lambda: geely_api.list_vehicles(
                                    self._cidpsso_token, self._user_id,
                                    self._country_code,
                                    idfa=self._idfa, idfv=self._idfv,
                                )
                            )
                            all_v = [v for v in (all_v_raw or []) if _valid_vin(v.get("vin"))]
                            self._vins = [v["vin"] for v in all_v]
                            # Counts, not records (VIN). Before this the empty
                            # case set no_vehicles with no log at all, so an
                            # owner with DEBUG on had nothing to go on (#32).
                            _LOGGER.debug(
                                "vehicle discovery: %d record(s) returned, "
                                "%d with a valid VIN",
                                len(all_v_raw or []), len(all_v))
                            if all_v_raw and not all_v:
                                _LOGGER.error("all vehicles had malformed VINs; aborting")
                        except Exception as e:  # noqa: BLE001 - logged, shown as a key
                            quote_failure(_LOGGER, self, e, "list_vehicles")
                            errors["base"] = "no_vehicles"
                        else:
                            # Reauth: update THIS entry's token, don't filter
                            # the entry's own VIN out (otherwise we'd see
                            # "all_configured" and the token never refreshes).
                            if self._reauth_entry is not None:
                                target_vin = self._reauth_entry.data.get(CONF_VIN)
                                matching = next(
                                    (v for v in all_v if v.get("vin") == target_vin),
                                    None,
                                )
                                if matching is None:
                                    errors["base"] = "no_vehicles"
                                else:
                                    return await self._finish_with_vehicle(matching)
                            else:
                                existing = _already_configured_vins(self.hass)
                                self._vehicles = [
                                    v for v in all_v
                                    if v.get("vin") and v.get("vin") not in existing
                                ]
                                if not self._vehicles and not all_v:
                                    errors["base"] = "no_vehicles"
                                elif not self._vehicles:
                                    return self.async_abort(reason="all_configured")
                                elif len(self._vehicles) == 1:
                                    return await self._finish_with_vehicle(self._vehicles[0])
                                else:
                                    return await self.async_step_pick_vehicle()

        return self.async_show_form(
            step_id="code",
            data_schema=vol.Schema({vol.Required("code"): str}),
            errors=errors,
            description_placeholders={"email": self._email or ""},
        )

    # ---- Step 3 (optional): pick vehicle when account has multiple ----

    def _picked(self, user_input: dict[str, Any]) -> dict | None:
        """The car a picker's answer names, as the form offered it."""
        key = user_input.get("vin")
        return self._offered.get(key) if isinstance(key, str) else None

    async def async_step_pick_vehicle(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            chosen = self._picked(user_input)
            if chosen is None:
                return self.async_abort(reason="unknown")
            return await self._finish_with_vehicle(chosen)

        options, self._offered = _picker_choices([
            (v["vin"], v.get("nickname") or v.get("model") or "Geely", v)
            for v in self._vehicles
        ])
        return self.async_show_form(
            step_id="pick_vehicle",
            data_schema=vol.Schema({vol.Required("vin"): vol.In(options)}),
        )

    async def _provision_legacy(self, vin: str, vehicle: dict) -> dict[str, Any]:
        """The legacy half of an entry: region, device id, and a fresh mTLS cert.

        One resolver for both callers. A first setup needs these four keys, and
        so does an entry coming back from the new platform - going there drops
        them, and the return trip used to restore only the session token, which
        left an entry that could not set up at all (#81). Provisioning is the
        same work either way: the device id is derived, not issued, and
        re-provisioning a cert for a VIN this account owns is what a fresh
        install does anyway.

        Raises _LegacyProvisionError carrying the abort reason, rather than
        returning a FlowResult - which is itself a dict and would be
        indistinguishable from the credentials on the way out.
        """
        # Which Geely backend this car lives on. It comes from the vehicle
        # record, not from the country the user picked: the two can differ, and
        # signing against the wrong one is what produces the opaque 1501
        # "geelyos verify error".
        # The fields region resolution reads, logged so an unrecognised market
        # can be diagnosed from a normal debug log. Region/market codes only -
        # but the record also carries the VIN and nickname, so it goes through
        # redact() rather than being printed whole, and through this flow's
        # scrub for a VIN under a name redact() does not know.
        _LOGGER.debug(
            "vehicle region fields: %s",
            self.without_secrets(geely_api.redact({
                k: vehicle.get(k) for k in (
                    "tspInfo", "edgeInfo", "serviceRegion", "saleMarket",
                    "dcCode", "deliveryCountryCode", "tcamMarket",
                )
            })),
        )
        detected = resolve_vehicle_region(vehicle)
        region = detected or DEFAULT_REGION
        if region in UNSUPPORTED_REGIONS:
            _LOGGER.error(
                "vehicle %s is registered in the %s region (%s), for which no "
                "app credentials are available", vin[-4:], region,
                UNSUPPORTED_REGIONS[region],
            )
            raise _LegacyProvisionError("wrong_region")
        if region in LOCAL_KEY_REGIONS:
            # An area whose app credentials only the owner can supply (#105).
            # Without the file, stop here as for an unsupported area: signing
            # it for EU is what produced the 1501 in the first place.
            try:
                backend = await self.hass.async_add_executor_job(
                    load_region_backend, self.hass.config.path(""), region)
            except LocalRegionKeysError as e:
                _LOGGER.error("vehicle %s is registered in the %s region: %s",
                              vin[-4:], region, e)
                raise _LegacyProvisionError("wrong_region") from None
            except Exception as e:  # noqa: BLE001 - the reader words what it expects
                # Past the reader's own error, one it did not expect would
                # leave the step whole, and Home Assistant's web server logs
                # that with its traceback.
                quote_failure(_LOGGER, self, e, "reading the %s area's keys", region)
                raise _LegacyProvisionError("wrong_region") from None
        else:
            backend = region_config(region)
        _LOGGER.debug("provisioning against the %s backend (%s)",
                      region, backend["cert_host"])

        device_id = hashlib.md5(f"ha:{self._user_id}:{vin}".encode()).hexdigest()
        cert_path, key_path = _storage_paths(self.hass, vin)
        try:
            await self.hass.async_add_executor_job(
                lambda: geely_api.provision_user_cert(
                    app_id=backend["app_id"],
                    app_secret=backend["app_secret"],
                    user_id=self._user_id,
                    cidpsso_token=self._cidpsso_token,
                    cert_out_path=cert_path,
                    key_out_path=key_path,
                    cert_host=backend["cert_host"],
                )
            )
        except geely_api.GeelyRegionError as e:
            # The abort says this line names the region that was detected; the
            # error names only the server that refused, and a record that
            # gives only a market no backend here knows falls back to another
            # region's backend. A record with no region at all is said as
            # such, not as the default it fell back to. On an area signed with
            # the owner's keys (#105) the refusal came from that area's own
            # server, so the likeliest cause is the keys, and the line says so.
            hint = (
                "; the app_id and app_secret in geely_region_keys.json are the "
                "first thing to check" if region in LOCAL_KEY_REGIONS else "")
            _LOGGER.error(
                "cert provisioning refused for a vehicle %s: %s%s",
                f"detected as region {detected}" if detected
                else f"whose record names no region (tried {region})",
                self.without_secrets(e), hint)
            raise _LegacyProvisionError("wrong_region") from None
        except Exception as e:  # noqa: BLE001 - logged, shown as an abort
            quote_failure(_LOGGER, self, e, "cert provisioning")
            raise _LegacyProvisionError("cert_failed") from None

        return {
            CONF_REGION:    region,
            CONF_DEVICE_ID: device_id,
            CONF_CERT_PATH: cert_path,
            CONF_KEY_PATH:  key_path,
        }

    async def _finish_with_vehicle(self, vehicle: dict) -> FlowResult:
        vin = vehicle["vin"]

        # SECURITY: final gate - never build storage paths or a config entry
        # from a VIN / user_id that isn't a strict identifier.
        if not _valid_vin(vin) or not _valid_user_id(self._user_id):
            _LOGGER.error("refusing to finish setup with malformed VIN/user_id")
            return self.async_abort(reason="unknown")

        # On re-auth: update the existing entry's token instead of creating
        # a new entry - preserves entity history, automations, and unique IDs.
        if self._reauth_entry is not None:
            # The entry's unique_id is "email:vin" and is not recomputed here,
            # so re-authenticating as a different account would leave the entry
            # labelled with one address while it operates as another. Requiring
            # the VIN to exist in the new account does not catch this: a second
            # household account normally lists the same car.
            previous_email = self._reauth_entry.data.get(CONF_EMAIL) or ""
            if previous_email and (self._email or "").lower() != previous_email.lower():
                _LOGGER.error(
                    "re-authentication used a different Geely account than the "
                    "one this entry was created with; aborting"
                )
                return self.async_abort(reason="reauth_account_mismatch")

            new_data = dict(self._reauth_entry.data)
            # Absent CONF_PLATFORM means legacy, so a legacy->legacy reauth
            # never needs to stamp it. But an entry that was on the NEW platform
            # can be reconfigured back to legacy through the shared picker, and
            # then its zeekr marker + session keys must go - otherwise __init__
            # would keep routing the entry to the new backend and silently
            # ignore the legacy credentials just obtained (a hybrid entry, the
            # mirror image of the one the zeekr branch guards against).
            new_data[CONF_CIDPSSO_TOKEN] = self._cidpsso_token
            new_data[CONF_USER_ID] = self._user_id
            new_data[CONF_DEVICE_IDFA] = self._idfa
            new_data[CONF_DEVICE_IDFV] = self._idfv
            # An entry returning from the new platform arrives without the
            # legacy half - the zeekr branch below drops it - and a refreshed
            # token cannot set up an entry that has no device id, no region and
            # no client certificate. Writing one anyway is what left an owner
            # with `KeyError: 'device_id'` on every reload and no way back
            # except restoring the whole instance from a backup (#81). A
            # legacy->legacy re-auth still keeps its own credentials and skips
            # this: the check is for what is missing, not for where the entry
            # has been.
            # Region is deliberately not in this list: entries created before
            # regions were tracked carry none and resolve to EU, which is the
            # backend they were provisioned against. Re-provisioning those
            # would be a behaviour change for working installs.
            if any(not new_data.get(k) for k in (
                    CONF_DEVICE_ID, CONF_CERT_PATH, CONF_KEY_PATH)):
                _LOGGER.info(
                    "this entry has no credentials for the original backend "
                    "(it was on the new platform); provisioning them again")
                try:
                    new_data.update(await self._provision_legacy(vin, vehicle))
                except _LegacyProvisionError as e:
                    return self.async_abort(reason=e.reason)
            update: dict[str, Any] = {"data": new_data}
            options = dict(getattr(self._reauth_entry, "options", None) or {})
            self.hass.config_entries.async_update_entry(self._reauth_entry, **update)
            await self.hass.config_entries.async_reload(self._reauth_entry.entry_id)
            return self.async_abort(
                reason="reconfigure_successful"
                if self.context.get("source") == "reconfigure"  # config_entries.SOURCE_RECONFIGURE (absent on some HA versions)
                else "reauth_successful")

        await self.async_set_unique_id(f"{self._email}:{vin}")
        self._abort_if_unique_id_configured()

        try:
            legacy = await self._provision_legacy(vin, vehicle)
        except _LegacyProvisionError as e:
            return self.async_abort(reason=e.reason)

        metadata = vehicle_metadata(vehicle)
        # The title needs something to show even for a car with neither a
        # nickname nor a model; the stored field stays empty so the device name
        # can fall through to the model code. The VIN's last four characters
        # only: Home Assistant's own log lines name an entry by its title.
        title = f"{metadata[CONF_VEHICLE_NICKNAME] or 'Geely'} ({vin[-4:]})"
        return self.async_create_entry(
            title=title,
            data={
                CONF_EMAIL:              self._email,
                CONF_COUNTRY_CODE:       self._country_code,
                CONF_CIDPSSO_TOKEN:      self._cidpsso_token,
                CONF_USER_ID:            self._user_id,
                CONF_VIN:                vin,
                # region, device id and the mTLS cert paths
                **legacy,
                CONF_DEVICE_IDFA:        self._idfa,
                CONF_DEVICE_IDFV:        self._idfv,
                **metadata,
                CONF_PRESSURE_UNIT:      self._pressure_unit,
                CONF_POLL_MODE:          self._poll_mode,
            },
        )

    # ---- Zeekr platform (new Geely EM app backend) ---------------------------
    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        """HA enters this step when the coordinator raises ConfigEntryAuthFailed."""
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_legacy()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Reconfigure button on an errored entry (HA 2024.7+).

        Shows the backend picker (async_step_platform) so a legacy entry can
        be MIGRATED to the new platform in place (the zeekr reauth branch
        re-stamps the entry); the entry's current platform is the default.
        """
        entry_id = self.context.get("entry_id")
        entry = self.hass.config_entries.async_get_entry(entry_id) if entry_id else None
        if entry is None:
            return await self.async_step_user()
        self._reauth_entry = entry
        self._platform_default = entry.data.get(CONF_PLATFORM, DEFAULT_PLATFORM)
        return await self.async_step_platform(user_input)

    @staticmethod
    @callback
    def async_get_options_flow(
        entry: config_entries.ConfigEntry,
    ) -> GeelyIntlOptionsFlow:
        return GeelyIntlOptionsFlow()


class GeelyIntlOptionsFlow(config_entries.OptionsFlow):
    """Lets the polling mode, tire-pressure unit and language be changed after
    setup, instead of being frozen at whatever was picked the first time."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        entry = self.config_entry
        current = {**entry.data, **entry.options}

        if user_input is not None:
            # A token pasted from a wrapped line carries the break, or a space
            # where the break was; neither is part of it. A field the owner
            # emptied can arrive without its key - the frontend leaves an empty
            # optional field out - and either way the override is gone.
            # Changing the pressure unit has to reach entities that already
            # exist: Home Assistant only reads suggested_unit_of_measurement
            # when an entity is first registered, so afterwards the display
            # unit lives in the registry and nothing the integration reports
            # will move it.
            new_unit = user_input.get(CONF_PRESSURE_UNIT)
            if new_unit and new_unit != current.get(CONF_PRESSURE_UNIT):
                _apply_pressure_unit(self.hass, entry, new_unit)
            return self.async_create_entry(title="", data=user_input)

        # New-platform vehicles are addressed by an opaque per-vehicle
        # token rather than the plain VIN, and it cannot be derived from
        # anything stored here. Offered only where it applies, and only as
        # an optional field: without it the entry behaves exactly as
        # before, reading status from the old platform.

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_POLL_MODE,
                    default=current.get(CONF_POLL_MODE, DEFAULT_POLL_MODE),
                ): vol.In(POLL_MODES),
                vol.Required(
                    CONF_PRESSURE_UNIT,
                    default=current.get(CONF_PRESSURE_UNIT, DEFAULT_PRESSURE_UNIT),
                ): vol.In(PRESSURE_UNITS),
                vol.Required(
                    CONF_FULL_EXPOSURE,
                    default=current.get(CONF_FULL_EXPOSURE, False),
                ): bool,
                # Usable pack size in kWh. 0 leaves Range At Full Charge
                # extrapolating the car's own estimate; a real figure makes it
                # the range at this car's own measured consumption instead. No
                # payload carries it and it cannot be guessed - the EX5 alone
                # ships 49.52, 60.22 and 68.39 kWh packs, and the rated range
                # moves again with the trim's wheels and weight.
                vol.Optional(
                    CONF_BATTERY_KWH,
                    default=float(current.get(CONF_BATTERY_KWH) or 0),
                ): vol.All(vol.Coerce(float), vol.Range(min=0, max=250)),
                # Degrees to add to Exterior Temperature, for an owner who has
                # measured their own car against its cluster. 0 for everyone
                # else, and deliberately not a shipped constant: five
                # synchronised samples read exactly +10, and a sixth, on a car
                # parked for hours, read ten the other way.
                vol.Optional(
                    CONF_EXTERIOR_TEMP_OFFSET,
                    default=float(current.get(CONF_EXTERIOR_TEMP_OFFSET) or 0),
                ): vol.All(vol.Coerce(float), vol.Range(min=-30, max=30)),
            }),
        )


def _apply_pressure_unit(hass, entry: config_entries.ConfigEntry, unit: str) -> None:
    """Re-point this vehicle's tire-pressure entities at a new display unit.

    Same mechanism the per-entity settings dialog uses, so history is kept and
    Home Assistant converts the stored kPa readings itself."""
    registry = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        if not any(reg_entry.unique_id.endswith(f"_{k}") for k in _TIRE_UNIQUE_ID_KEYS):
            continue
        registry.async_update_entity_options(
            reg_entry.entity_id, "sensor", {"unit_of_measurement": unit}
        )
