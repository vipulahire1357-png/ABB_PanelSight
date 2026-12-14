# Troubleshooting

| Symptom | Cause / action |
| --- | --- |
| `Python 3.11 was not found` | Install Python 3.11. For a new installation create `.venv` with `py -3.11 -m venv .venv`; do not recreate an existing environment automatically. |
| pip install fails | No internet/proxy: configure the internal mirror in `%APPDATA%\pip\pip.ini`. |
| `CONFIGURATION ERROR: ...` | Message names the variable. Fix `.env`. Production rejects mock / insecure TLS. |
| `ABBY_MODEL must be set` | Set the exact model ID from the Abby documentation. |
| ERROR verdict, `HTTP 401/403` | Invalid/expired key or wrong `ABBY_AUTH_HEADER`/`ABBY_AUTH_SCHEME`. Not retried. |
| ERROR, `HTTP 404` | Wrong `ABBY_BASE_URL`/`ABBY_CHAT_PATH`. |
| ERROR, `HTTP 400` | Unsupported model or parameter (e.g. thinking level). Check model docs. |
| ERROR, `RATE_LIMITED` | Lower `MAX_CONCURRENCY`, retry later. |
| ERROR, `INVALID_MODEL_RESPONSE` | Model did not follow the JSON contract. Try `ABBY_RESPONSE_MODE=json_schema` if supported, or another model. Never bypassed. |
| SSL errors | Set `CA_BUNDLE` to the corporate CA; do not disable TLS. |
| REVIEW `CANDIDATE_COUNT_MISMATCH` | Auto candidates missed/extra ferrules: draw `ferrule` ROIs manually inside the row. |
| REVIEW `UNREADABLE_LABEL` | Recapture without glare/blur, closer, perpendicular. |
| REVIEW `TERMINAL_UNVERIFIED` | Terminal marking not legible in the row ROI; enlarge ROI upward or recapture. |
| REVIEW `INCOMPLETE_COVERAGE` | A required ROI type is missing. |
| Auto-propose finds nothing | Heuristics are tuned on synthetic images; draw ROIs manually. |
| Mock gives UNREADABLE on real photos | Expected: the mock only knows synthetic sample images. |
| GUI does not open | Check `data\logs\panelsight.log`; verify `python -c "import tkinter"`. |
| `already used for a different job` | Use a new inspection ID (*New ID*). |
