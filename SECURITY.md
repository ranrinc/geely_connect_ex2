# Security Policy

## Reporting a Vulnerability

If you discover a security issue (such as credential leakage in logs/diagnostics, unsafe file handling, or TLS verification bypasses), please report it privately rather than opening a public issue:

- **GitHub Security Advisory**: [Open a private advisory](https://github.com/ranrinc/geely_connect_ex2/security/advisories/new)

## Credential & Data Handling

- **mTLS & Session Tokens**: `cidpsso_token`, `device_id`, and per-device mTLS certificate/key paths are stored in Home Assistant's `.storage` and are masked in diagnostics and error logs via `api.hide_values()` / `api.redact()`.
- **Local Region Keys**: Custom app credentials for `LOCAL_KEY_REGIONS` are read from `/config/geely_region_keys.json` on disk and are never stored in the config entry or emitted in diagnostics.
- **No Remote Telemetry**: This integration communicates only between your Home Assistant instance and Geely's official API servers.
