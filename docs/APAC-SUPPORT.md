# APAC & Geely EX2 Support (`E22H` / `E22H-G`)

**Geely Connect for EX2** is scoped specifically to the **Geely EX2 (`E22H`)** and **Geely EX2 Max (`E22H-G`)** on the Geely Global **APAC** backend (`apis.ecloudkr.com`).

## Supported Models

| Model Code | Friendly Name | Platform |
| :--- | :--- | :--- |
| `E22H` | `EX2` | Geely Global APAC (`apis.ecloudkr.com`) |
| `E22H-G` | `EX2 Max` | Geely Global APAC (`apis.ecloudkr.com`) |

## Authentication & Transport

1. **Email + OTP Login**: Authenticates through the Geely Global APAC ID/SSO flow (`cidpsso_token`, `user_id`) and provisions a per-device mTLS certificate and key pair stored in Home Assistant `.storage`.
2. **Automatic Region Detection**: When your garage returns `E22H` or `E22H-G`, the APAC backend (`apis.ecloudkr.com`) is selected automatically.
3. **Removed EM / Zeekr Backend**: The experimental EM (`zeekr_*`) cloud backend from upstream `YossiKon/geely-connect` has been removed in this fork.

## EX2 Telemetry Differences

- **Tire Status**: EX2 reports per-corner tire pressure warnings (`OK` / `LOW`) rather than numeric kPa/psi or tire temperature values.
- **System Notifications**: `sensor.*_system_alerts` tracks active alerts and supported push notification channels (`Parking Abnormality`, `Charge End Remind`, `Battery Thermal Warning`, `Anti-Theft`).
- **No Sunroof / Hybrid / V2L**: Sunroof, sunshade, hybrid/fuel, cabin humidity, steering wheel heat, parking comfort, and V2L discharge entities are omitted.
