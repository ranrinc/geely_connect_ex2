# Remote Controls & Capability Support (Geely EX2)

Remote commands are sent to the Geely Global APAC telematics endpoint (`PUT /remote-control/vehicle/telematics/{VIN}`) and gated by the vehicle's capability flags where applicable.

## Locks & Access

| Entity | Command (`serviceId`) | Notes |
| :--- | :--- | :--- |
| `lock.*_doors` | `RDL_2` (`lock` / `unlock`) | Central door lock and unlock |
| `button.*_unlock_trunk` | `RDU_2` (`target: trunk`) or `RTU` (`tailgate.rtu`) | Releases the tailgate latch |
| `button.*_unlock_frunk` | `rlu` (`operation: 1`, `rlu.target: 1`) | Created when advertised by vehicle capabilities |
| `button.*_find_car` | `RHL` (`rhl: horn-light-flash`) | Flashes lights and sounds horn |
| `button.*_refresh_data` | — | Forces an immediate coordinator poll |

## Windows & Climate

| Entity | Command (`serviceId`) | Notes |
| :--- | :--- | :--- |
| `cover.*_all_windows` | `RWS_2` (`target: window`) | Opens or closes all four windows (`open_cover` / `close_cover`) |
| `switch.*_window_ventilation` | `RWS_2` (`target: window`) | Opens windows to the ventilation gap |
| `climate.*_climate` | `RCC_2` | Target temperature (`15.5–28.5 °C`), `rapid_heating`, `rapid_cooling` presets |
| `switch.*_defrost` | `RCC_2` (`defrost`) | Front windshield defrost |
| `switch.*_g_clean` | `RCC_2` (`rcc.ventilation: cabin`) | Cabin air purification cycle (6 min) |
| `select.*_seat_*` | `RCC_2` | Created only when `seat.heat.enabled` or `seat.vent.enabled` is explicitly `true` |

## Charging

| Entity | Command (`serviceId`) | Notes |
| :--- | :--- | :--- |
| `switch.*_charging` | Charge server start/stop | Starts or stops AC charging |
| `switch.*_scheduled_charging` | Charge server schedule | Enables or disables scheduled charging |
| `time.*_scheduled_charging_start` | Charge server schedule | Scheduled charging start time |
| `time.*_scheduled_charging_end` | Charge server schedule | Scheduled charging end time |

## Removed Non-EX2 Controls

`cover.*_sunroof`, `cover.*_sunshade`, `switch.*_parking_comfort`, and `switch.*_steering_wheel_heat` are not present on Geely EX2 (`E22H` / `E22H-G`) and have been removed.
