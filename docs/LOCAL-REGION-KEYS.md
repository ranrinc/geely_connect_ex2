# Local Region Keys (`geely_region_keys.json`)

For regions listed in `LOCAL_KEY_REGIONS` in `custom_components/geely_connect_ex2/const.py` (such as `AE`), Geely Connect for EX2 does not ship hard-coded `app_id` / `app_secret` credentials in the repository.

If your region requires local app credentials:

1. Create `/config/geely_region_keys.json` in your Home Assistant configuration directory (next to `configuration.yaml`).
2. Add your region entry:

```json
{
  "AE": {
    "app_id": "YOUR_APP_ID",
    "app_secret": "YOUR_APP_SECRET"
  }
}
```

3. Restart Home Assistant or reload the **Geely Connect for EX2** integration.

## Security Notes

- `geely_region_keys.json` is read from disk at setup time and is never stored inside Home Assistant's `.storage` config entry or included in diagnostics exports.
- Standard Geely EX2 APAC accounts (`apis.ecloudkr.com`) do **not** need `geely_region_keys.json`.
