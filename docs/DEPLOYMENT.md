# Deployment (Windows 10/11)

## Prerequisites
- Python 3.11 64-bit (python.org installer, per-user install, "py launcher" enabled). No admin rights needed.
- Package access: internet or internal PyPI mirror for `requirements.txt` (configure `pip.ini` if needed).
- Abby: ABB network/VPN, outbound HTTPS 443 to `ABBY_BASE_URL`; Abby API key.
- Gemini (only if authorized): outbound HTTPS to `generativelanguage.googleapis.com`; Google API key;
  written authorization for external image processing (`GEMINI_DATA_APPROVAL_REF`).
- Corporate TLS inspection: set `CA_BUNDLE` to the corporate CA file. Never disable `VERIFY_TLS` in production.

## Installation
1. Extract `ABB_PanelSight_Production_v1.0.0.zip` to a local folder (e.g. `C:\Users\<user>\PanelSight`).
2. Run `setup.bat`. It never overwrites an existing `.env`.
3. Edit `.env`: `APP_MODE=production`, `VISION_PROVIDER=abby`, `ABBY_API_KEY`, `ABBY_MODEL`,
   `AUTHORIZED_REVIEWERS`. Restrict file permissions on `.env` to the user/service account.
4. Copy approved Golden References into `references\`.
5. `run.bat` -> verify health with `.venv\Scripts\python.exe main.py --health`.
   Optional live connectivity test (text only, no images): `.venv\Scripts\python.exe scripts\health_check.py --live`.

## Configuration in production
Startup is refused for: mock provider, `VERIFY_TLS=false`, mock scenarios. Unapproved references are
rejected on load. Gemini requires `ALLOW_EXTERNAL_IMAGE_PROCESSING=true` and `GEMINI_DATA_APPROVAL_REF`.

## Data, retention, backup, recovery
- `data\panelsight.db` (SQLite, WAL), `data\logs\` (rotating JSON logs, 5 x 5 MB), `output\inspection_*`.
- Backup: close the app, copy `data\` and `output\` to the approved backup location; or online
  `python -c "from panelsight.storage.db import Database; Database('data/panelsight.db').backup('backup/panelsight.db')"`.
- Recovery: restore `data\panelsight.db` and `output\`; `main.py --init-db` applies pending migrations.
- Retention follows the plant quality record policy; PanelSight never deletes records.
- Upgrades: extract the new version to a new folder, copy `.env`, `data\`, `output\`, `references\`.

## Production acceptance requirements
1. Windows acceptance of setup/run/demo/test scripts on the target image.
2. Live Abby verification: endpoint, model ID, image payload format, JSON mode behaviour.
3. Approved Golden References for the target panel types.
4. Accuracy study on approved, ground-truthed plant images (`scripts/benchmark.py --live`), with zero
   false PASS required for acceptance and documented REVIEW rate.
5. IT security review (data flows, key storage, logging) and Quality sign-off of the SOP.
