# ABB PanelSight Phase 5 integration report

## Outcome

**Software integration completed.** Phase 5 wiring approval, deterministic comparison, evidence storage and review are connected to single-image and panel-batch submissions. Legacy single-device and unsigned Phase 4 references retain their existing comparison paths.

**Offline validation passed.** The integrated application was tested with live calls disabled. Synthetic results are reported below.

**Ready for controlled pilot** on an authorized, authenticated workstation after deployment checks. Automatic absence verification remains disabled by default.

**Production qualification pending.** Real-image accuracy, defect escape rates, tolerances, station performance and quality-owner approval remain unmeasured.

## Architecture

1. Primary hierarchical perception produces device and ferrule observations. Spatial analysis associates observations with devices and rows.
2. An authenticated project administrator reviews the generated configuration and approves the complete wiring arrangement. The immutable signature binds the exact reference version, image, perception, correction history, spatial evidence, slot model and configuration. Observed positions remain separate from independently verified terminal geometry.
3. The comparison router selects legacy, hierarchical v1 or signed hierarchical v2. The v2 engine checks device and row ownership, sequence, counts, bounded geometry and coverage before classifying findings. Deterministic comparison makes no API calls.
4. A REVIEW with a suspected absence may enter bounded verification when explicitly enabled. A durable database claim precedes any paid request. The sealed evidence is checked and a new comparison revision is published. Failed or inconclusive evidence cannot confirm absence. Administrator attestation remains available.
5. Versioned results, evidence hashes and OpenCV annotations are retained. Review and history parse both hierarchical schemas and legacy reports.

## Integration decisions and compatibility

- Replaced the delivered baseline-compatible comparison files after checking them against the stated Phase 4 commit. Merged application hooks into the actual repository.
- Added signed draft review tokens to reject stale or altered approval context. The server checks project administrator access and records the approver and time.
- A single configuration approval replaces per-device confirmation for Phase 5. Physical terminal entry remains optional.
- Extended migration 0012 with claim state and a unique inspection/plan key. Claims survive uncertain failures and prevent automatic duplicate requests. Transport retries are disabled for targeted absence calls.
- Preserved v1 report digests and added v2 parsing, review, history and annotation support. Signature parsing uses a bounded thread-safe cache.
- Sleeve displacement alone produces REVIEW for the physical connection. The current perception contract provides sleeve boxes and row associations, which cannot independently establish a moved terminal connection. Reliable substitutions and reciprocal swaps retain their classified findings.
- Adjusted the delivered offline socket guard for Windows asyncio wakeup sockets. Historical workflow tests explicitly select unsigned Phase 4 reference mode.
- Production settings require wiring signatures. Existing references are never automatically converted or approved.

## Database

Disposable SQLite migration, reversal to 0011, reapplication of 0012 and integrity checks passed. The local development database was backed up and checked before applying migrations 0009 through 0012. The verified backup is in `backups/phase5-pre-migration-20261221T034836Z-1556cb210598421f98796fccc60681e8.sqlite3`. No production database was accessed. The local database contained no references or inspections at migration time.

## Offline validation

All commands used the project virtual environment with `PANELSIGHT_LIVE_TESTS=0` and `PYTHONDONTWRITEBYTECODE=1`. Fresh short pytest temporary paths avoided Windows path-length issues.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/phase5 tests/hierarchical_comparison tests/test_phase5_workflow.py tests/test_phase4_workflow.py --basetemp .p5t4 --tb=short -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest -q --basetemp .p5t5 --tb=short -p no:cacheprovider
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

The final targeted run passed 174 tests. The full suite passed 760 tests, with 3 skipped and 8 subtests passed. Django checks reported no issues and no pending model changes. Earlier targeted application runs also covered historical photo and label workflows.

## Synthetic comparison

The benchmark uses 34 generated cases per variant. It measures deterministic decision behavior and comparison latency. It does not measure image recognition accuracy, ABBY latency or factory performance.

```powershell
$out = Join-Path "output" ("phase5-bench-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m hierarchical_comparison.benchmark synthetic --out $out
```

| Metric | Phase 4 provisional | Phase 4 admin terminals | Phase 5 |
| --- | ---: | ---: | ---: |
| False PASS | 0% | 0% | 0% |
| False FAIL | 0% | 0% | 0% |
| Unnecessary REVIEW | 100% | 16.67% | 5.56% |
| PASS on correct observable cases | 0% | 83.33% | 94.44% |
| Confirmed defect detection | 21.43% | 85.71% | 78.57% |
| Median comparison latency | 19.424 ms | 18.873 ms | 21.338 ms |
| p95 comparison latency | 31.554 ms | 29.053 ms | 35.261 ms |

Phase 5 defers the synthetic position-displacement case to REVIEW because the sleeve box cannot establish the physical connection. Missing-object cases also require positive absence evidence. Latencies are local measurements and vary by run.

## Security and reliability

- Production requires authentication, explicit hosts, HTTPS, a strong secret, verified ABBY TLS and persistent storage paths. Verify filesystem permissions and TLS termination on the pilot host.
- Upload limits, image validation, redaction, project-scoped access, immutable revisions and file compensation remain in the existing workflow.
- Comparison claims serialize publication. Absence claims prevent concurrent duplicate paid calls. A crash after claiming can leave an unresolved claim. Review the evidence manually before any separately authorized recovery.
- Physical terminal connection localization needs independent real-image validation. A suspected displacement remains subject to operator review.
- Backup and restore commands and shadow testing are documented in [the pilot guide](PHASE_05_PILOT_GUIDE.md). Deployment permissions, backup rehearsal and monitoring require operator verification.

## Pilot and qualification

Follow [the pilot guide](PHASE_05_PILOT_GUIDE.md) and [readiness checklist](PHASE_05_PRODUCTION_READINESS.md). Freeze configurations and obtain independent ground truth. Measure false PASS, false FAIL, unnecessary REVIEW, per-defect recall, latency and paid calls. Stop a run on any false PASS. Production release requires quality-owner and operations approval.

## Startup

```powershell
cd D:\New\ABB_PanelSight
$env:DJANGO_SETTINGS_MODULE = "panelsight.settings"
$env:PANELSIGHT_REQUIRE_AUTH = "1"
$env:PANELSIGHT_REQUIRE_WIRING_SIGNATURE = "1"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Create a pilot administrator with `manage.py createsuperuser` if needed. Configure approved ABBY credentials through the protected environment. Live verification requires explicit authorization and the procedure in the pilot guide.

## Cleanup

The extracted delivery, temporary test directories and generated benchmark output from this integration were removed. The original Phase 5 ZIP and migration backup are retained. Pre-existing `.pytest-tmp-*` directories are candidates for removal after confirming no process uses them. The pre-existing deletion of the Phase 4 ZIP was left untouched.

## File inventory

### Modified

- `.env.example`
- `README.md`
- `hierarchical_comparison/README.md`
- `hierarchical_comparison/__init__.py`
- `hierarchical_comparison/engine.py`
- `hierarchical_comparison/evidence.py`
- `hierarchical_comparison/synthetic.py`
- `hierarchical_comparison/visualization.py`
- `panelsight/production.py`
- `panelsight/settings.py`
- `tests/test_hierarchical_labels.py`
- `tests/test_hierarchical_reference.py`
- `tests/test_panel_photo_workflow.py`
- `tests/test_panel_workflow.py`
- `tests/test_phase4_workflow.py`
- `webapp/inspection_views.py`
- `webapp/models.py`
- `webapp/services/comparison.py`
- `webapp/services/hierarchy.py`
- `webapp/services/history.py`
- `webapp/services/inspections.py`
- `webapp/services/panels.py`
- `webapp/services/phase4.py`
- `webapp/services/reporting.py`
- `webapp/services/review.py`
- `webapp/services/review_presentation.py`
- `webapp/static/webapp/js/workflow.js`
- `webapp/templates/webapp/_hierarchy_device.html`
- `webapp/templates/webapp/_hierarchy_devices.html`
- `webapp/templates/webapp/inspection_review.html`
- `webapp/templates/webapp/inspection_setup.html`
- `webapp/views.py`

### Added

- `Docs/PHASE_05_INTEGRATION_REPORT.md`
- `Docs/PHASE_05_PILOT_GUIDE.md`
- `Docs/PHASE_05_PRODUCTION_READINESS.md`
- `Docs/absence_verification_config.example.json`
- `Docs/wiring_comparison_config.example.json`
- `adaptive_verification/absence.py`
- `hierarchical_comparison/approval.py`
- `hierarchical_comparison/benchmark.py`
- `hierarchical_comparison/cache.py`
- `hierarchical_comparison/engine_v2.py`
- `hierarchical_comparison/schemas_v2.py`
- `hierarchical_comparison/sequence.py`
- `hierarchical_comparison/signature.py`
- `hierarchical_comparison/tolerance.py`
- `hierarchical_comparison/wiring.py`
- `hierarchical_comparison/wiring_config.py`
- `hierarchical_comparison/wiring_evidence.py`
- `tests/phase5/__init__.py`
- `tests/phase5/conftest.py`
- `tests/phase5/helpers.py`
- `tests/phase5/test_p5_benchmark_concurrency.py`
- `tests/phase5/test_p5_defects.py`
- `tests/phase5/test_p5_integrity_absence.py`
- `tests/phase5/test_p5_positive_match.py`
- `tests/phase5/test_p5_visualization.py`
- `tests/test_phase5_workflow.py`
- `webapp/migrations/0012_phase5_absence_verification.py`
- `webapp/services/phase5.py`
- `webapp/static/webapp/js/wiring_approval.js`
- `webapp/templates/webapp/_wiring_approval.html`
- `webapp/templates/webapp/_wiring_rows.html`
