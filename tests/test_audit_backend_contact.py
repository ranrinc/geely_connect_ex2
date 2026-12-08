"""ARCH-3: honest contact freshness during grace and recovery."""
import asyncio
import http.client
import json
import types
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from conftest import FAKE_VIN, have_homeassistant, load
from run import skip
from test_init_lifecycle import _mod, _quoted_clean, _real_quoter, _setup


def _bind_ha_refresh(m, coord):
    """Mirror HA DataUpdateCoordinator._async_refresh on the fake coordinator:
    catch UpdateFailed/ConfigEntryAuthFailed into last_exception and
    last_update_success=False, and leave last_exception untouched on success."""
    coord.last_update_success = True
    coord.last_exception = None

    async def _async_refresh():
        try:
            coord.data = await coord.update_method()
        except (m.UpdateFailed, m.ConfigEntryAuthFailed) as err:
            coord.last_exception = err
            coord.last_update_success = False
        else:
            coord.last_update_success = True

    coord.async_refresh = _async_refresh
    return coord


def test_grace_snapshot_retains_successful_contact_time_and_reports_disconnected():
    m = _mod()
    _, hass, _, api, _, _ = _setup(m)
    coord = _bind_ha_refresh(m, hass.data["geely_connect_ex2"]["e1"]["coordinator"])
    sensor = load("sensor").GeelyLastUpdatedSensor(coord, FAKE_VIN, "Fake car")
    connected = load("binary_sensor").GeelyConnectivity(coord, FAKE_VIN, "Fake car")
    sensor._stamp()
    first = sensor.native_value

    def failed():
        raise ValueError("offline")

    api.vehicle_status = failed
    asyncio.run(coord.async_refresh())
    sensor._stamp()
    assert sensor.native_value == first
    assert connected.is_on is False
    assert coord.last_update_success is True, "general grace availability should remain"


def test_clock_advances_only_on_real_status_success_through_failure_and_recovery():
    m = _mod()
    sensor_mod = load("sensor")
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = [stamp]
    with patch.object(sensor_mod._dt_util, "utcnow", side_effect=lambda: now[0]):
        _, hass, _, api, _, _ = _setup(m)
        coord = _bind_ha_refresh(m, hass.data["geely_connect_ex2"]["e1"]["coordinator"])
        entity = sensor_mod.GeelyLastUpdatedSensor(coord, FAKE_VIN, "Fake car")
        connected = load("binary_sensor").GeelyConnectivity(coord, FAKE_VIN, "Fake car")
        entity._stamp()
        assert entity.native_value == stamp
        assert connected.is_on

        def failed():
            raise ValueError("offline")

        good = api.vehicle_status
        api.vehicle_status = failed
        for attempt in range(3):
            now[0] = stamp + timedelta(minutes=attempt + 1)
            asyncio.run(coord.async_refresh())
            assert coord.last_update_success is (attempt < 2)
            entity._stamp()
            assert entity.native_value == stamp
            assert not connected.is_on

        api.vehicle_status = good
        recovered = stamp + timedelta(hours=1)
        now[0] = recovered
        asyncio.run(coord.async_refresh())
        entity._stamp()
        assert entity.native_value == recovered and connected.is_on


def test_connected_stays_on_during_healthy_in_flight_poll():
    m = _mod()
    _, hass, _, api, _, _ = _setup(m)
    bundle = hass.data["geely_connect_ex2"]["e1"]
    coord = _bind_ha_refresh(m, bundle["coordinator"])
    connected = load("binary_sensor").GeelyConnectivity(coord, FAKE_VIN, "Fake car")
    assert connected.is_on is True

    seen = {}
    orig_pos = api.request_position_refresh
    orig_status = api.vehicle_status

    def pos_probe():
        seen["position"] = connected.is_on
        return orig_pos()

    def status_probe():
        seen["status"] = connected.is_on
        return orig_status()

    api.request_position_refresh = pos_probe
    api.vehicle_status = status_probe
    # Force a position wake so both PAI and status round-trips are observed.
    bundle["poll_state"]["force_secondary"] = True
    asyncio.run(coord.async_refresh())
    assert seen == {"position": True, "status": True}, seen
    assert connected.is_on is True


def test_refused_or_auth_failed_primary_status_does_not_claim_contact():
    m = _mod()
    sensor_mod = load("sensor")
    for outcome in ({"code": 5000, "data": {}}, load("api").GeelyAuthError("revoked")):
        _, hass, _, api, _, _ = _setup(m)
        coord = _bind_ha_refresh(m, hass.data["geely_connect_ex2"]["e1"]["coordinator"])
        connected = load("binary_sensor").GeelyConnectivity(coord, FAKE_VIN, "Fake car")
        entity = sensor_mod.GeelyLastUpdatedSensor(coord, FAKE_VIN, "Fake car")
        entity._stamp()
        previous = coord.geely_last_successful_contact
        api.status_results = [outcome]
        asyncio.run(coord.async_refresh())
        assert coord.last_update_success is False
        assert isinstance(coord.last_exception, (m.UpdateFailed, m.ConfigEntryAuthFailed))
        assert not connected.is_on
        entity._stamp()
        assert coord.geely_last_successful_contact == previous
        assert entity.native_value == previous


def test_uncontacted_coordinator_and_legacy_test_double_do_not_invent_success():
    if not have_homeassistant():
        skip("homeassistant not installed")
    sensor = load("sensor")
    coord = types.SimpleNamespace(data={}, last_update_success=False,
                                  geely_last_successful_contact=None)
    entity = sensor.GeelyLastUpdatedSensor(coord, FAKE_VIN, "Fake car")
    entity._stamp()
    assert entity.native_value is None
    del coord.geely_last_successful_contact
    entity._stamp()
    assert entity.native_value is None
    coord.last_update_success = True
    entity._stamp()
    assert entity.native_value is not None


def test_explicit_refresh_stays_quiet_in_grace_and_fails_past_it():
    m = _mod()
    sensor_mod = load("sensor")
    button_mod = load("button")
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = [stamp]
    with patch.object(sensor_mod._dt_util, "utcnow", side_effect=lambda: now[0]):
        _, hass, _, api, _, _ = _setup(m)
        bundle = hass.data["geely_connect_ex2"]["e1"]
        coord = _bind_ha_refresh(m, bundle["coordinator"])
        poll_state = bundle["poll_state"]
        good = api.vehicle_status

        def failed():
            raise ValueError("offline")

        button = button_mod.GeelyRefreshButton(hass, bundle)

        # During the grace a press stays quiet, as it always has, so a script
        # that ends with one does not stop on an error; Connected says the
        # car was not reached. Each press still drives the forced-press path.
        api.vehicle_status = failed
        for i in range(2):
            pos_before = api.calls.count("position")
            asyncio.run(button.async_press())
            assert poll_state.get("force_secondary") is True
            assert api.calls.count("position") == pos_before + 1, f"press {i + 1} did not wake"
            assert coord.last_update_success, "general availability grace must remain"
            assert not coord.geely_status_success

        # Past the grace the press fails, quoting the scrubbed error.
        try:
            asyncio.run(button.async_press())
        except button_mod.HomeAssistantError as err:
            assert str(err) == "Geely sync failed: vehicle_status: offline", str(err)
        else:
            raise AssertionError("a press past the grace was reported as successful")
        assert not coord.last_update_success

        # Recovery succeeds and spends force_secondary.
        api.vehicle_status = good
        state_before = api.calls.count("state")
        asyncio.run(button.async_press())
        assert coord.geely_status_success
        assert coord.last_update_success
        assert api.calls.count("state") == state_before + 1
        assert "force_secondary" not in poll_state
        assert "force_woke" not in poll_state


def test_refresh_press_succeeds_when_overlapping_refresh_hits_grace():
    """On HA versions without a coordinator refresh lock, another refresh can
    overlap a Refresh press during its secondary reads. The press's own status
    read still stamps the contact time, the overlapping grace failure turns
    Connected off, and the press, whose refresh succeeded, does not raise."""
    m = _mod()
    sensor_mod = load("sensor")
    button_mod = load("button")
    t0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    now = [t0]
    with patch.object(sensor_mod._dt_util, "utcnow", side_effect=lambda: now[0]):
        _, hass, _, api, _, _ = _setup(m)
        bundle = hass.data["geely_connect_ex2"]["e1"]
        coord = _bind_ha_refresh(m, bundle["coordinator"])
        button = button_mod.GeelyRefreshButton(hass, bundle)

        # Intercept the press's secondary read (after its own vehicle_status
        # has stamped geely_last_successful_contact) to run an overlapping
        # refresh whose vehicle_status fails into grace.
        overlapped = [False]
        orig_status = api.vehicle_status
        orig_state = api.vehicle_status_state

        async def _async_add_executor_job(fn, *args):
            if fn == orig_state and not overlapped[0]:
                overlapped[0] = True
                api.vehicle_status = lambda: (_ for _ in ()).throw(
                    ValueError("overlap glitch"))
                try:
                    await coord.async_refresh()
                finally:
                    api.vehicle_status = orig_status
            return fn(*args)

        hass.async_add_executor_job = _async_add_executor_job
        now[0] = t0 + timedelta(seconds=10)
        asyncio.run(button.async_press())
        assert overlapped[0]
        assert coord.geely_last_successful_contact == t0 + timedelta(seconds=10)
        assert coord.geely_status_success is False


def test_grace_press_stays_quiet_and_past_grace_quotes_todays_scrubbed_error():
    """HA never clears last_exception after recovery. A later grace failure is
    logged with today's scrubbed error and the press stays quiet, so the stale
    exception from an earlier outage is never quoted; past the grace the press
    quotes the new last_exception, scrubbed."""
    m = _mod()
    sensor_mod = load("sensor")
    button_mod = load("button")
    quote, secret, words = _real_quoter()
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = [t0]
    with patch.object(sensor_mod._dt_util, "utcnow", side_effect=lambda: now[0]):
        _, hass, _, api, _, _ = _setup(m)
        api.without_secrets = quote
        bundle = hass.data["geely_connect_ex2"]["e1"]
        coord = _bind_ha_refresh(m, bundle["coordinator"])
        connected = load("binary_sensor").GeelyConnectivity(coord, FAKE_VIN, "Fake car")
        button = button_mod.GeelyRefreshButton(hass, bundle)
        good = api.vehicle_status

        # 1) Earlier outage goes past grace, populating coord.last_exception.
        api.vehicle_status = lambda: (_ for _ in ()).throw(
            ValueError("last week's outage"))
        for i in range(3):
            now[0] = t0 + timedelta(minutes=i + 1)
            asyncio.run(coord.async_refresh())
        assert coord.last_update_success is False
        assert "last week's outage" in str(coord.last_exception)

        # 2) Recovery: last_update_success returns to True, while HA keeps the
        #    stale last_exception on the coordinator.
        api.vehicle_status = good
        now[0] = t0 + timedelta(days=7)
        asyncio.run(coord.async_refresh())
        assert coord.last_update_success is True
        assert "last week's outage" in str(coord.last_exception)

        # 3) New grace failures containing a secret and the full VIN: the press
        #    stays quiet, and the poll's warning carries today's error, scrubbed.
        api.vehicle_status = lambda: (_ for _ in ()).throw(
            ValueError(f"today's blip: {words}"))
        for step in (1, 2):
            now[0] = t0 + timedelta(days=7, minutes=step)
            with patch.object(m._LOGGER, "warning") as warn:
                asyncio.run(button.async_press())
            logged = " ".join(c.args[0] % c.args[1:] for c in warn.call_args_list)
            assert "today's blip" in logged, logged
            assert "last week's outage" not in logged, logged
            _quoted_clean(logged, secret)
            assert f"...{FAKE_VIN[-4:]}" in logged, logged
            assert coord.last_update_success is True
            assert connected.is_on is False

        # 4) Third failure goes past grace: quotes today's past-grace error.
        api.vehicle_status = lambda: (_ for _ in ()).throw(
            ValueError(f"sustained outage: {words}"))
        now[0] = t0 + timedelta(days=7, minutes=3)
        try:
            asyncio.run(button.async_press())
        except button_mod.HomeAssistantError as err:
            msg = str(err)
        else:
            raise AssertionError("past-grace press did not fail")
        assert "sustained outage" in msg, msg
        assert "today's blip" not in msg, msg
        _quoted_clean(msg, secret)
        assert coord.last_update_success is False
        assert connected.is_on is False


