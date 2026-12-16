# Validation report

## Executed checks

| Check | Result |
| --- | --- |
| Original regression suite | 327 passed, 3 skipped, 8 subtests passed in 50.50 s |
| Final regression suite | 343 passed, 3 skipped, 8 subtests passed |
| Django system and migration checks | Passed, no model changes pending beyond the new migration |
| Python dependency consistency | `pip check` passed |
| Production deployment check | Passed with HSTS warning W004 |
| Production WSGI smoke | HTTP redirect 301, forwarded HTTPS liveness and readiness 200, unauthenticated home 302, login 200 |
| Evidence audit | Read-only migrated temporary copy of the local database, zero records and files, default evidence directory absent |
| Backup and restore | Isolated management commands and populated synthetic tests passed, including tamper and overwrite checks |
| Local migration | Reviewed the additive SQL, verified an online database-only snapshot, and applied `webapp.0006`. No registered evidence or default evidence directory existed. |
| Perception evaluation | Six generated images, two held-out samples, 10 true positive ferrules |
| Comparison evaluation | 27 generated cases, nine held-out cases, binding and split checks passed |
| Dependency advisory check | 18 explicitly listed public runtime packages checked against PyPI release metadata, zero reported advisories |
| Repository scan | Bounded current-tree and ZIP scan, no high-confidence findings |

The skipped tests require opt-in live ABBY access or Windows symlink privileges. The automated junction-escape test passed. The production smoke test uses an isolated empty database and a simulated trusted proxy header. It does not validate a real TLS termination device.

The pre-migration database snapshot is stored in `%LOCALAPPDATA%\ABB_PanelSight\backups\phase7-pre-migration-20261216T103331Z-5d4ca85b`. Its manifest records the SHA-256 digest and empty evidence inventory. This database-only snapshot is not a substitute for a quiesced backup of populated evidence.

After migration, comparison of 16 existing tables found no removed or changed rows. Django added one content type and four permissions. SQLite integrity and foreign-key checks passed.

## Browser workflow

A local browser exercised project creation, synthetic image upload, crop confirmation, Golden Reference generation and correction, submission, inspection setup and submission, result review, filters, history metadata and an exact original download. The submitted synthetic comparison returned PASS. The browser harness used a fake in-process perception client, an isolated database and temporary evidence.

Physical camera capture, touch gestures and a real workstation display were not tested. The browser session did not establish visual accuracy on industrial images.

## Offline metrics

The synthetic perception test split returned precision and recall of 1.0, OCR exact match of 0.90 and complete extraction accuracy of 0.5. One deliberately incorrect confident label was included. See [synthetic_perception_metrics.json](synthetic_perception_metrics.json).

The synthetic comparison test split contained five defective, two correct and two review cases. Four defective cases returned FAIL and one returned REVIEW. No false PASS was observed. The one-sided 95% upper bound was 0.4507 for the five defective cases. See [synthetic_comparison_metrics.json](synthetic_comparison_metrics.json).

These results verify the evaluation paths. They cannot establish industrial accuracy. No live ABBY request was made. Actual token usage, real OCR quality, end-to-end latency, and capacity on target hardware remain unmeasured.

## Local audit artifact

The first Windows snapshot audit encountered an open SQLite handle during temporary cleanup. A copy remained at `C:\Users\Admin\AppData\Local\Temp\panelsight-audit-z_jmpwy5\snapshot.sqlite3`. A cleanup command was blocked by tool policy. The audit code now closes its SQLite handles, and subsequent runs completed. Have the authorized local owner review and remove the temporary copy under the applicable data-retention policy.
