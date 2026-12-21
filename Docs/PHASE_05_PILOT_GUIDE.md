# Phase 5 pilot guide

## Start a local pilot

Use an approved workstation and a dedicated development database and evidence directory. Keep the existing manual inspection as the release decision throughout shadow testing.

```powershell
cd D:\New\ABB_PanelSight
$env:DJANGO_SETTINGS_MODULE = "panelsight.settings"
$env:PANELSIGHT_REQUIRE_AUTH = "1"
$env:PANELSIGHT_REQUIRE_WIRING_SIGNATURE = "1"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Create a superuser only if the pilot has no administrator account. Configure the approved ABBY endpoint, model and API key through the existing environment or protected `.env`. Use `PANELSIGHT_REFERENCE_ROOT` and `PANELSIGHT_MEDIA_ROOT` for protected, writable storage. The local settings use `data/panelsight.sqlite3`. Assign project administrators, associates and reviewers through Django administration. Use separate accounts and restrict access to the service account and authorized operators.

The ABBY client requires `ABBY_API_KEY` and the approved `ABBY_BASE_URL` and `ABBY_MODEL`. Set `ABBY_VERIFY_SSL=true`. Review `ABBY_CHAT_PATH`, `ABBY_MAX_CONCURRENCY`, `ABBY_MAX_RETRIES`, `ABBY_TIMEOUT_S` and `ABBY_TOTAL_DEADLINE_S` with the deployment owner. Supply secrets through the protected environment or the client's protected `.env`. Django settings such as `PANELSIGHT_REQUIRE_AUTH` and the Phase 5 configuration paths are read from the process environment.

For an approved HTTPS deployment, use `panelsight.production`, a unique strong `PANELSIGHT_DJANGO_SECRET`, explicit `PANELSIGHT_ALLOWED_HOSTS`, absolute `PANELSIGHT_DATABASE_PATH`, `PANELSIGHT_REFERENCE_ROOT` and `PANELSIGHT_MEDIA_ROOT`. Configure trusted HTTPS origins when needed. Use a production WSGI server and TLS termination. Verify secure cookies, TLS verification, storage permissions and authentication before opening network access. Never put credentials in reports.

## Administrator procedure

1. Sign in, choose the project and generate a Golden Reference from a clear crop.
2. Review device types, labels, OCR and both ordered ferrule rows. Save any corrections, then reload the review. Resolve ownership decisions and confirm completeness for every row.
3. Approve the complete wiring configuration and submit. Physical terminal geometry is optional. Only enter it when independently verified.
4. Inspect the reference metadata for the version and wiring signature digest. To update a Phase 4 or Phase 5 reference, choose **Create new version**, generate and approve the new version. Existing references and results remain unchanged.

## Operator procedure

1. Select the approved reference, upload or capture a crop, and submit the inspection. Panel batches support multiple prepared device crops.
2. Review the overall verdict and each device's upper and lower counts, sequences and positions. Green marks match, red marks confirmed defects, and amber marks required review. Dashed outlines mark projected expected regions.
3. For unreadable or obscured evidence, recapture the crop. A project administrator can attest to a visibly empty projected region using the review form. Keep the original comparison revision and inspect the new revision.
4. Record the independent manual verdict before revealing PanelSight results. Preserve all images, metadata, revisions and annotations for evaluation.

## Targeted verification

Automatic absence verification is disabled by default. Obtain written authorization for the image set, project, model, time window and paid requests. Copy `Docs/absence_verification_config.example.json` to a protected pilot configuration file, set `enabled` to `true` for the isolated pilot, and set `PANELSIGHT_ABSENCE_VERIFICATION_CONFIG` to its absolute path before starting the service. Keep call and timeout limits bounded. Restart and run authorized pilot crops. A clean PASS makes no targeted request. Suspected absences may trigger bounded verification. Failed, incomplete or conflicting evidence remains reviewable. A claimed request is never automatically repeated after an uncertain failure. Use administrator attestation for unresolved cases. Measure confirmed-empty precision against independent ground truth before any wider enablement. Disable the setting and restart to stop further calls.

After authorization, use a new file in an existing protected pilot directory. The example path below must be replaced with the approved location.

```powershell
$config = "D:\PanelSightPilot\absence-config.json"
if (Test-Path -LiteralPath $config) { throw "Choose a new pilot configuration path" }
$settings = Get-Content -Raw -LiteralPath .\Docs\absence_verification_config.example.json | ConvertFrom-Json
$settings.enabled = $true
[System.IO.File]::WriteAllText($config, ($settings | ConvertTo-Json), [System.Text.UTF8Encoding]::new($false))
$env:PANELSIGHT_ABSENCE_VERIFICATION_CONFIG = $config
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Stop the server and remove the environment setting to disable targeted calls in the next process.

For custom wiring thresholds, set `PANELSIGHT_WIRING_COMPARISON_CONFIG` to a reviewed JSON file based on the provided example. Record its digest and freeze it for each measurement run. Keep `PANELSIGHT_REQUIRE_WIRING_SIGNATURE=1`. Historical unsigned references continue through Phase 4.

## Backup and recovery

Stop application writers before a full snapshot. Choose new protected paths for the following commands.

```powershell
.\.venv\Scripts\python.exe manage.py backup_panelsight --destination D:\PanelSightBackups\pilot-snapshot --quiesced
.\.venv\Scripts\python.exe manage.py restore_panelsight --source D:\PanelSightBackups\pilot-snapshot
.\.venv\Scripts\python.exe manage.py restore_panelsight --source D:\PanelSightBackups\pilot-snapshot --destination D:\PanelSightRestore\pilot-rehearsal
```

The snapshot includes the database and reference evidence. Retain required configuration and approved media separately. Restore into a new protected location and verify integrity before switching paths. The Phase 5 migration backup is a database snapshot of the local development database.

## Real-image evaluation

Freeze code, configuration, model and prompts for each run. Two independent reviewers label devices, ferrules, ownership, visibility, defects and observability, with adjudication for disagreements. Include representative MCBs, fuses and terminal groups, multiple operators, lighting, angles and crop sizes. Stage defects only on an authorized training panel.

For tolerance calibration, collect at least five independent, verified-correct captures per reference. Extract signed horizontal and vertical deviations by position from their comparison revisions. The offline `hierarchical_comparison.tolerance.calibrate` function accepts the reference signature digest, per-position deviation pairs, capture count and the reviewed tolerance configuration. Review its median and median absolute deviation statistics with the quality owner. The application uses bounded geometry-derived defaults unless an approved configuration is supplied. Per-position calibration records require the programmatic signature builder. Create a new reference version for any approved change and repeat the measurement run.

Record precision and recall by defect and device type, OCR accuracy, false PASS, false FAIL, unnecessary REVIEW, ERROR, calls per crop, and median and p95 latency. Report confidence intervals and all false PASS cases. Compare Phase 4 and Phase 5 on the same stored perception and ground truth. Any false PASS stops the run for investigation and regression testing. The quality owner must approve thresholds and the release decision.
