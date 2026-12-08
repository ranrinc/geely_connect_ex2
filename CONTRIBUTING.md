# Contributing to Geely Connect for EX2

Contributions for **Geely EX2 / EX2 Max (`E22H` / `E22H-G`)** telemetry, controls, dashboards, and bug fixes are welcome at [ranrinc/geely_connect_ex2](https://github.com/ranrinc/geely_connect_ex2).

## Project Scope

This repository is intentionally scoped to:
- **Models**: Geely EX2 (`E22H`) and Geely EX2 Max (`E22H-G`).
- **Backend**: Geely Global APAC platform (`apis.ecloudkr.com` and local-key regions where configured).

Pull requests that re-introduce non-EX2 hardware entities (hybrid/fuel, sunroof/sunshade, V2L discharge, numeric TPMS pressures/temperatures) or the removed EM/Zeekr backend are outside the scope of this fork.

## Development & Tests

CI requires **100% line coverage** across `custom_components/geely_connect_ex2/*.py`, plus Hassfest and HACS validation.

Run the test suite and coverage check locally before opening a PR:

```bash
python -m coverage run --source=custom_components/geely_connect_ex2 tests/run.py
python -m coverage report --fail-under=100 --show-missing
```

If you modify `custom_components/geely_connect_ex2/geely-card.js`, ensure Playwright is installed so the browser card tests in `tests/test_cards_in_a_browser.py` run as well.

## Privacy & Redaction

When sharing telemetry captures or diagnostics in issues or PRs:
- Remove or mask real VINs, `cidpsso_token`, `user_id`, email addresses, GPS coordinates, and mTLS certificates/keys.
- Never commit `.pem`, `.key`, `.crt`, or real `geely_region_keys.json` files.
