# Geely Connect for EX2

[![Add to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ranrinc&repository=geely_connect_ex2&category=integration)
[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/default)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> **Attribution & Credit:** This repository is a **Geely EX2 / EX2 Max (`E22H` / `E22H-G`) APAC-only** fork of **[YossiKon/geely-connect](https://github.com/YossiKon/geely-connect)** by **[@YossiKon](https://github.com/YossiKon)**, whose reverse-engineered Geely protocol and field mappings are derived from **[nitaybz/geely-global-ha](https://github.com/nitaybz/geely-global-ha)** under the MIT License. See [`NOTICE.txt`](NOTICE.txt) and [`LICENSE`](LICENSE).

> **Unofficial, community-built integration.** Not affiliated with, endorsed by, or supported by Geely. Use at your own risk.

A **Geely EX2 (`E22H` / `E22H-G`)** Home Assistant integration and Geely Global App replica dashboard built specifically around the telemetry, controls, and notification channels available on the Geely EX2.

## What Changed in This EX2-Only Fork

All entities, backends, and UI elements not used by the Geely EX2 APAC telemetry and capabilities have been removed so your Home Assistant device page and dashboard stay clean and accurate:

- **EX2-Only Vehicle Series**: `VEHICLE_SERIES` set to `E22H` and `SERIES_TO_FRIENDLY_NAME` scoped to `E22H` (`EX2`) and `E22H-G` (`EX2 Max`).
- **APAC Backend Only**: Removed the experimental EM (`zeekr_*`) backend; connects directly via the Geely Global APAC platform (`apis.ecloudkr.com`).
- **Removed Non-EX2 Features**:
  - **Hybrid / Fuel**: Removed all fuel level, fuel range, combined range, fuel consumption, fuel flap, engine coolant/speed/oil health, and petrol/battery odometer split entities and UI sections.
  - **Sunroof & Sunshade**: Removed `cover.*_sunroof`, `cover.*_sunshade`, and sunroof/sunshade UI controls.
  - **Unsupported Cabin & Comfort Entities**: Removed `cabin_humidity`, `steering_wheel_heat` / `steering_wheel_heating`, `parking_comfort`, `battery_temp_maintenance`, `scheduled_trip_weekly`, `scheduled_trip_one_off`, and V2L `discharge_current` / `discharge_voltage`.
  - **Numeric TPMS Pressures & Temperatures**: Removed numeric `tire_pressure_*` (`kPa`/`psi`/`bar`) and `tire_temp_*` sensors; EX2 provides per-corner tire pressure warnings (`OK` / `LOW`).
  - **Seat Heat / Vent**: Gated strictly on explicit `seat.heat.enabled` / `seat.vent.enabled` capability flags instead of defaulting to enabled.

## Available Geely EX2 Entities

### Sensors
- **Battery & Range**: `battery` (`%`), `electric_range` (`km`), `range_at_full_charge` (`km`), `efficiency` (`km/kWh`), `average_consumption` (`kWh/100km`), `power_consumption_trip` (`kWh/100km`).
- **Charging**: `charger_connection` (`Disconnected` / `Plugged in` / `Charging`), `time_to_full_charge` (`min`), `charge_complete`, `charging_power` (`kW`), `charge_current` (`A`), `charge_voltage` (`V`), `dc_charge_current` (`A`), `dc_charge_voltage` (`V`), `pack_power` (`kW`).
- **Driving & Maintenance**: `total_mileage` (`km`), `trip_meter` (`km`), `trip_meter_2` (`km`), `speed` (`km/h`), `average_speed` (`km/h`), `altitude` (`m`), `engine_state`, `park_brake`, `12v_battery` (`%`), `12v_voltage` (`V`), `days_to_service`, `distance_to_service` (`km`), `last_trip` (`km`), `trip_in_progress` (`km`).
- **Climate & Alerts**: `interior_temperature` (°C), `exterior_temperature` (°C, gated by `exteriorTempValidity`), `vehicle_alarm`, `service_warning`, `srs_airbag_status`, `window_close_reminder`, `power_mode`, `system_alerts`, `car_reported_at`, `last_updated`.

### Binary Sensors
- **Openings & Locks**: `door_driver`, `door_passenger`, `door_rear_left`, `door_rear_right`, `trunk`, `hood` (frunk), `door_lock_driver`, `door_lock_passenger`, `door_lock_rear_left`, `door_lock_rear_right`, `trunk_lock`.
- **Safety & Charging**: `driver_seatbelt`, `passenger_seatbelt`, `charger_plug`, `plugged_in_reported`, `park_brake_engaged`, `connected`.
- **Warnings & Security (`_state`)**: `tire_warning_fl`, `tire_warning_fr`, `tire_warning_rl`, `tire_warning_rr`, `service_warning`, `srs_airbag_warning`, `window_close_reminder`, `overheat_warning`, `vehicle_alarm`, `immobilizer`, `drive_inhibition`, `stolen_vehicle_tracking`, `vehicle_protection_vpd`, `live_detection`, `valet_mode`, `car_locator`, `remote_services`, `health_charging`.

### Controls
- **Locks & Access**: `lock.*_doors` (Lock / Unlock), `button.*_unlock_trunk`, `button.*_unlock_frunk`, `button.*_find_car`, `button.*_refresh_data`.
- **Windows & Climate**: `cover.*_all_windows`, `switch.*_window_ventilation`, `climate.*_climate`, `switch.*_defrost`, `switch.*_g_clean`.
- **Charging**: `switch.*_charging`, `switch.*_scheduled_charging`, `time.*_scheduled_charging_start`, `time.*_scheduled_charging_end`.

## Dashboard & Built-in Cards

- **Custom Cards (`geely-card.js`)**: Automatically registered in Home Assistant (`custom:geely-card`, `custom:geely-card-top`, `custom:geely-card-compact`, `custom:geely-card-mini`, `custom:geely-card-strip`).
- **Geely EX2 Dashboard**: Paste [`dashboards/dashboard-geely-ex2.yaml`](dashboards/dashboard-geely-ex2.yaml) into Home Assistant (**Settings → Dashboards → Add dashboard → ⋮ Edit → Raw configuration editor**).

## Documentation

- [`docs/APAC-SUPPORT.md`](docs/APAC-SUPPORT.md) — APAC (`apis.ecloudkr.com`) backend & Geely EX2 (`E22H` / `E22H-G`) support details
- [`docs/CONTROL_SUPPORT.md`](docs/CONTROL_SUPPORT.md) — Verified remote controls, window/climate actions, and charging commands on Geely EX2
- [`docs/LOCAL-REGION-KEYS.md`](docs/LOCAL-REGION-KEYS.md) — Supplying local app credentials via `geely_region_keys.json` for `LOCAL_KEY_REGIONS`

## Installation

### Option 1: HACS (Recommended)

1. Click **Open in HACS** above (or in HACS go to **Integrations → ⋮ → Custom repositories**, add `https://github.com/ranrinc/geely_connect_ex2` with category **Integration**).
2. Download **Geely Connect for EX2** and restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → Geely Connect for EX2**.
4. Sign in with your Geely Global account.

### Option 2: Manual

1. Copy `custom_components/geely_connect_ex2/` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.
2. Go to **Settings → Devices & Services → Add Integration → Geely Connect for EX2**.
3. Sign in with your Geely Global account.

## License & Credits

- **Fork Maintainer**: Richard Tirtadji (`@ranrinc`) — Geely EX2 / EX2 Max fork under the [MIT License](LICENSE).
- **Upstream Integration**: Forked from **[YossiKon/geely-connect](https://github.com/YossiKon/geely-connect)** by **[@YossiKon](https://github.com/YossiKon)**.
- **Protocol & Field Mappings**: Derived from **[nitaybz/geely-global-ha](https://github.com/nitaybz/geely-global-ha)** under the MIT License (see [`NOTICE.txt`](NOTICE.txt) and [`LICENSE`](LICENSE)).

Unofficial, provided "as is" with no warranty. Not affiliated with Geely or ECARX. Remote commands are used at your own risk.
