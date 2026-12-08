"""Binary sensors for Geely (international): door/lock/trunk/hood/seatbelt states."""
# -----------------------------------------------------------------------------
# Portions of this file - the reverse-engineered Geely protocol / field mappings
# (the parts that required protocol research) - are derived from
# nitaybz/geely-global-ha, used under the MIT License. See NOTICE.txt.
# Original framework, security hardening and transport are our own work.
# -----------------------------------------------------------------------------
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .helpers import api_serves, walk as _walk

_SAFE = ("vehicleStatus", "additionalVehicleStatus", "drivingSafetyStatus")
_CLIM = ("vehicleStatus", "additionalVehicleStatus", "climateStatus")
_EV   = ("vehicleStatus", "additionalVehicleStatus", "electricVehicleStatus")
_MAINT = ("vehicleStatus", "additionalVehicleStatus", "maintenanceStatus")
# The secondary status endpoint, where the *Active flags live.
_STATE = ("_state",)

# (key, friendly_name, path, device_class, on_when_value_in)
# Friendly names drop the redundant "open" / "unlocked" suffix - HA's
# device-class already shows the on/off labels (e.g. "Open" vs "Closed"
# for door class).
# Per-key icon overrides (some sensors look better with custom icons than
# what the device_class default provides).
_ICONS: dict[str, str] = {
    "hood_open":        "mdi:car",
    "trunk_open":       "mdi:car-back",
    "driver_seatbelt":  "mdi:seatbelt",
    "charger_plugged_in": "mdi:ev-plug-type2",
    "tire_warning_fl": "mdi:car-tire-alert",
    "tire_warning_fr": "mdi:car-tire-alert",
    "tire_warning_rl": "mdi:car-tire-alert",
    "tire_warning_rr": "mdi:car-tire-alert",
    "service_warning": "mdi:wrench-clock",
    "srs_airbag_warning": "mdi:airbag",
    "window_close_reminder": "mdi:window-open-variant",
    "overheat_warning": "mdi:thermometer-alert",
    "vehicle_alarm_armed": "mdi:shield-car",
    "passenger_seatbelt": "mdi:seatbelt",
    "immobilization_state": "mdi:car-key",
    "inhibition_state": "mdi:shield-lock",
    "svt_state": "mdi:radar",
    "vpd_active": "mdi:shield-check",
    "live_detection": "mdi:motion-sensor",
    "valet_mode": "mdi:account-key",
    "car_locator_active": "mdi:map-marker-radius",
    "remote_service_enabled": "mdi:cloud-check",
    "health_charging": "mdi:battery-heart",
}


SPECS: tuple[tuple[str, str, tuple[str, ...], BinarySensorDeviceClass | None, tuple[Any, ...]], ...] = (
    # All four doors prefixed "Door" so they group together in HA's
    # alphabetical device-page list. Same for entity_id keys.
    ("door_driver",          "Door Driver",       (*_SAFE, "doorOpenStatusDriver"),         BinarySensorDeviceClass.DOOR,    ("1", 1)),
    ("door_passenger",       "Door Passenger",    (*_SAFE, "doorOpenStatusPassenger"),      BinarySensorDeviceClass.DOOR,    ("1", 1)),
    ("door_rear_left",       "Door Rear-Left",    (*_SAFE, "doorOpenStatusDriverRear"),     BinarySensorDeviceClass.DOOR,    ("1", 1)),
    ("door_rear_right",      "Door Rear-Right",   (*_SAFE, "doorOpenStatusPassengerRear"),  BinarySensorDeviceClass.DOOR,    ("1", 1)),
    ("trunk_open",           "Trunk",             (*_SAFE, "trunkOpenStatus"),              BinarySensorDeviceClass.OPENING, ("1", 1)),
    # OPENING rather than no class, which is what the trunk beside it uses.
    # Without one, Home Assistant has no labels to show and falls back to
    # On/Off - so this one panel read "Off" in a row of things reading
    # "Closed" (#40). The state itself is unchanged: a binary sensor is always
    # on/off underneath, and the device class only decides what that is called
    # on screen, so nothing keyed on the state moves.
    ("hood_open",            "Hood",              (*_SAFE, "engineHoodOpenStatus"),         BinarySensorDeviceClass.OPENING, ("1", 1)),
    # SAFETY, so the label says which way round the field is: on = Unsafe.
    # Measured on a real E2 by the owner who first questioned it (#72): the
    # entity read Off with the belt buckled and On with it released, wait for
    # a poll in between - so `true` is UNBUCKLED. Two E2 files read `true`
    # parked; an EX5 file reads `false` on all seven belts parked with the
    # engine off, which fits the same reading whether that car reports the
    # bare buckle or a warning that needs an occupant. Nothing keyed on the
    # state moves: on/off is unchanged, only what the frontend calls it.
    ("driver_seatbelt",      "Driver Seatbelt",   (*_SAFE, "seatBeltStatusDriver"),         BinarySensorDeviceClass.SAFETY,  ("true", True)),
    # `statusOfChargerConnection` - values:
    #   0 = unplugged
    #   1 / 2 / 3 = a cable is present
    # This entity answers only "is a cable present", which is why every
    # non-zero code counts. The codes do NOT reliably say more than that: 3
    # is often called "charging", but a 41-minute DC fast charge at ~92 kW
    # held the field at 1 from plug to unplug (#10). Whether the car is
    # actually charging is sensor._is_charging - the composite that also
    # reads the DC contactor and the sign of the pack current - and that is
    # what switch.charging follows.
    ("charger_plugged_in",   "Charger Plug",      (*_EV,   "statusOfChargerConnection"),    BinarySensorDeviceClass.PLUG,    ("1", 1, "2", 2, "3", 3)),
    # `trunkLockStatus`, beside the open/closed sensor and read by nothing until
    # now. It is the only observable signal that the Unlock Trunk button did
    # anything: on the cars in #20 the command releases the latch without the
    # gate moving, so "the indicators flashed" was all anyone had to go on.
    #
    # The polarity is not a guess. In three real payloads the field tracks
    # `centralLockingStatus` exactly - both 1 while the car was locked, both 0
    # while it was not - and that field is documented in lock.py as 1/2 locked,
    # 0 unlocked. So 0 is the unlocked code here too, which with device_class
    # LOCK is what "on" has to mean.
    ("trunk_unlocked",       "Trunk Lock",        (*_SAFE, "trunkLockStatus"),              BinarySensorDeviceClass.LOCK,    ("0", 0)),
    # The four individual door locks, on exactly the footing trunkLockStatus
    # was added on. In a capture across a real lock/unlock cycle all four moved
    # with `centralLockingStatus` and with each other - 1/1/1/1 while the car
    # was locked, 0/0/0/0 while it was not - so 0 is the unlocked code here
    # too, which with device_class LOCK is what "on" has to mean.
    #
    # The aggregate lock entity says whether the car is locked; these say
    # which door is not, which is the question after a "car unlocked" alert.
    # In the same capture the tailgate command moved trunkLockStatus 1 -> 0 -> 1
    # while all four of these stayed 1, so they are genuinely per-door and not
    # four copies of one flag.
    ("door_lock_driver",     "Door Lock Driver",    (*_SAFE, "doorLockStatusDriver"),        BinarySensorDeviceClass.LOCK,    ("0", 0)),
    ("door_lock_passenger",  "Door Lock Passenger", (*_SAFE, "doorLockStatusPassenger"),     BinarySensorDeviceClass.LOCK,    ("0", 0)),
    ("door_lock_rear_left",  "Door Lock Rear Left", (*_SAFE, "doorLockStatusDriverRear"),    BinarySensorDeviceClass.LOCK,    ("0", 0)),
    ("door_lock_rear_right", "Door Lock Rear Right", (*_SAFE, "doorLockStatusPassengerRear"), BinarySensorDeviceClass.LOCK,   ("0", 0)),
    # Charging (reported) and Plugged In (reported) - the new platform's
    # `isCharging` / `isPluggedIn` booleans - were retired in #88. The first
    # payload taken there during a charge has both false while
    # statusOfChargerConnection reads 3 and the AC pair carries 227.5 V at
    # 30 A: Charger Plug, the Charging switch and Charging Power all said
    # charging, from fields verified on real sessions (#10, #17), and these two
    # said not. Purged by __init__'s obsolete list under their old keys. The
    # E2's own `isPluggedIn` is another matter - see _PLUGGED_IN_REPORTED.
    # Park brake, on/off beside the mapped text sensor that names the code -
    # the same pairing `statusOfChargerConnection` already has (Charger Plug
    # here, Charger Connection there), and for the same reason: an automation
    # wants on/off, a dashboard wants a word.
    #
    # This one is the reason `off_values` exists. Every other entity above
    # treats "not an on value" as off, which cannot be said here: 3 (engaged)
    # and 9 (released) are the only codes any car has been seen sending, out of
    # a set nobody has enumerated, so a fourth code has to read unknown rather
    # than be filed as released. That was the reporter's own design (#41) and
    # it is better than the answer given first, which was to refuse the entity.
    # 0/1 ride along from the original mapping - unproven, not disproven. An
    # E2 sends 1 in every file from it, all parked (#72), which fits 1 for
    # engaged; the cards' driving lock reads this entity there.
    ("park_brake_engaged",   "Park Brake Engaged", (*_SAFE, "electricParkBrakeStatus"),     None,                            ("3", 3, "1", 1), (), ("9", 9, "0", 0)),
    # Geely EX2 (E22H-G) & system alert / notification binary sensors
    ("passenger_seatbelt",       "Passenger Seatbelt",              (*_SAFE, "seatBeltStatusPassenger"),     BinarySensorDeviceClass.SAFETY,  ("true", True)),
    ("tire_warning_fl",          "Tire Warning FL",                 (*_MAINT, "tyrePreWarningDriver"),       BinarySensorDeviceClass.PROBLEM, ("1", 1, "2", 2)),
    ("tire_warning_fr",          "Tire Warning FR",                 (*_MAINT, "tyrePreWarningPassenger"),    BinarySensorDeviceClass.PROBLEM, ("1", 1, "2", 2)),
    ("tire_warning_rl",          "Tire Warning RL",                 (*_MAINT, "tyrePreWarningDriverRear"),   BinarySensorDeviceClass.PROBLEM, ("1", 1, "2", 2)),
    ("tire_warning_rr",          "Tire Warning RR",                 (*_MAINT, "tyrePreWarningPassengerRear"), BinarySensorDeviceClass.PROBLEM, ("1", 1, "2", 2)),
    ("service_warning",          "Service Warning",                 (*_MAINT, "serviceWarningStatus"),       BinarySensorDeviceClass.PROBLEM, ("1", 1, "2", 2)),
    ("srs_airbag_warning",       "SRS Airbag Warning",              (*_SAFE, "srsStatus"),                   BinarySensorDeviceClass.PROBLEM, ("1", 1, "2", 2)),
    ("window_close_reminder",    "Window Close Reminder",           (*_CLIM, "winCloseReminder"),            BinarySensorDeviceClass.PROBLEM, ("1", 1)),
    ("vehicle_alarm_armed",      "Vehicle Alarm",                   (*_SAFE, "vehicleAlarm"),                None,                            ("1", 1)),
    # Secondary status endpoint (_state) security & telematics flags
    ("overheat_warning",         "Overheat Warning",                (*_STATE, "overheatState"),              BinarySensorDeviceClass.HEAT,    ("1", 1)),
    ("immobilization_state",     "Immobilizer",                     (*_STATE, "immobilizationState"),        None,                            ("1", 1)),
    ("inhibition_state",         "Drive Inhibition",                (*_STATE, "inhibitionState"),            None,                            ("1", 1)),
    ("svt_state",                "Stolen Vehicle Tracking",         (*_STATE, "svtState"),                   None,                            ("1", 1)),
    ("vpd_active",               "Vehicle Protection (VPD)",        (*_STATE, "vpdActive"),                  None,                            ("1", 1)),
    ("live_detection",           "Live Detection",                  (*_STATE, "liveDetectionState"),         None,                            ("1", 1)),
    ("valet_mode",               "Valet Mode",                      (*_STATE, "valetModeState"),             None,                            ("1", 1)),
    ("car_locator_active",       "Car Locator",                     (*_STATE, "carLocatorActive"),           None,                            ("1", 1)),
    ("remote_service_enabled",   "Remote Services",                 (*_STATE, "rvsEnable"),                  None,                            ("1", 1)),
    ("health_charging",          "Health Charging",                 (*_STATE, "healthChargingActive"),       None,                            ("1", 1)),
)

# Removed (redundant with proper entities):
#   - doors_unlocked   → lock.<vin>_doors
#   - defrost_active   → switch.<vin>_defrost
#   - preclimate_active → climate.<vin>_climate (hvac_mode)
#   - charging         → switch.<vin>_charging
# These unique_ids are listed in __init__._OBSOLETE_UNIQUE_ID_PATTERNS so
# HA purges them on next reload.


_PLUGGED_IN_REPORTED = (
    "plugged_in_reported", "Plugged In (reported)", (*_EV, "isPluggedIn"),
    BinarySensorDeviceClass.PLUG, ("true", "True"), (), ("false", "False"),
)

_STATE_ONLY = frozenset(s[0] for s in SPECS if s[2][:1] == _STATE)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback) -> None:
    bundle = hass.data[DOMAIN][entry.entry_id]
    coordinator = bundle["coordinator"]
    vin = bundle["vin"]
    device_name = bundle.get("device_name") or f"Geely ({vin})"
    verdict = bundle.get("propulsion")
    charges = verdict.charges if verdict else True
    serves_state = api_serves(bundle.get("api"), "state")
    entities: list[BinarySensorEntity] = [
        GeelyBinarySensor(coordinator, vin, device_name, *s) for s in SPECS
        # No socket, no plug sensor - see Verdict.charges.
        if (charges or s[0] != "charger_plugged_in")
        and (serves_state or s[0] not in _STATE_ONLY)
    ]
    # The cable's own flag, on a car whose catalogue declares the E2's
    # charging scheme - see _PLUGGED_IN_REPORTED.
    if charges and (bundle.get("capabilities") or {}).get("charging.code_3_is_plugged"):
        entities.append(GeelyBinarySensor(coordinator, vin, device_name, *_PLUGGED_IN_REPORTED))
    # Connectivity: is the integration currently reaching the car's cloud?
    entities.append(GeelyConnectivity(coordinator, vin, device_name))
    add_entities(entities)


class GeelyConnectivity(CoordinatorEntity, BinarySensorEntity):
    """On when the last status GET succeeded - off during data grace too."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator, vin: str, device_name: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"geely_{vin}_bs_connected"
        self._attr_name = "Connected"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, vin)},
            manufacturer="Geely",
            name=device_name,
        )

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.last_update_success and getattr(
            self.coordinator, "geely_status_success", True))

    @property
    def available(self) -> bool:
        # Always available so it can report "disconnected".
        return True


class GeelyBinarySensor(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, vin: str, device_name: str, key: str,
                 friendly_name: str, path: tuple[str, ...],
                 device_class: BinarySensorDeviceClass | None,
                 on_values: tuple[Any, ...],
                 absent_values: tuple[Any, ...] = (),
                 off_values: tuple[Any, ...] = ()) -> None:
        super().__init__(coordinator)
        self._path = path
        self._on_values = on_values
        # Values that mean "this car does not have the feature" rather than
        # "the feature is off". Without this the entity reads a confident Off on
        # hardware that is not fitted.
        self._absent_values = absent_values
        # When set, the ONLY values that mean off - everything unrecognised
        # then reads unknown instead. For a field whose full code set nobody
        # has enumerated, "not on" is not the same claim as "off". Empty for
        # every entity that can say what off is, which keeps their behaviour
        # exactly as it was.
        self._off_values = off_values
        self._attr_unique_id = f"geely_{vin}_bs_{key}"
        self._attr_name = friendly_name
        if device_class is not None:
            self._attr_device_class = device_class
        icon = _ICONS.get(key)
        if icon:
            self._attr_icon = icon
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, vin)},
            manufacturer="Geely",
            name=device_name,
        )

    @property
    def is_on(self) -> bool | None:
        v = _walk(self.coordinator.data or {}, self._path)
        if v is None or v in self._absent_values:
            return None
        if v in self._on_values:
            return True
        if self._off_values:
            return False if v in self._off_values else None
        return False
