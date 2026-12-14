# Testing and acceptance

## Automated tests (`python -m pytest`)
| Suite | Content |
| --- | --- |
| `tests/unit/test_config.py` | defaults, production guards, parsing, provider prerequisites, secret redaction |
| `tests/unit/test_imaging.py` | loading, EXIF, invalid files, pixel/size limits, crops, padding, transforms, quality, encoding |
| `tests/unit/test_set_of_mark.py` | deterministic ordering, label placement without occlusion, unmarked crop preserved |
| `tests/unit/test_schema.py` | strict response validation (extra fields, invalid/duplicate/missing marks, truncation, guessing) |
| `tests/unit/test_reference.py` | reference validation, approval, normalization without substitution, hashing, blind context |
| `tests/unit/test_engine.py` | PASS/FAIL/REVIEW/ERROR rules, terminal assignment, sequence, orientation, conflicts, fusion, fail-closed |
| `tests/unit/test_runner.py` | concurrency limit, ordering, timeout, rate limit/Retry-After, retry limits, cancel, deadline, permits |
| `tests/unit/test_caching.py` | cache keys, TTL, invalidation, fallback, Gemini explicit cache (fake SDK) |
| `tests/unit/test_providers.py` | Abby payload/headers/errors (HTTPX MockTransport), Gemini config/usage/errors (fake SDK), no fallback |
| `tests/unit/test_storage_reporting.py` | SQLite persistence, immutability, append-only reviews, backup, reports, ZIP, legacy v1, no overwrite |
| `tests/integration/test_pipeline_e2e.py` | 13 mock scenarios end-to-end, manual ROIs, marks, variants, idempotency, multi-image, production guards |
| `tests/regression/test_regression.py` | verdict/issue snapshots for samples, ROI proposals, prompt version |
| `tests/ui/test_gui_smoke.py` | full GUI workflow (needs a display; skipped otherwise) |

`scripts/smoke_test.py`: 8 offline end-to-end scenarios incl. the 6 mandatory ones, with report and ZIP checks.

## Acceptance checklist (to be executed by ABB)
- [ ] Windows 10/11: fresh and existing installation commands, demo seeding, worker startup, web startup and tests on the target machine image.
- [ ] GUI walk-through per `OPERATOR_SOP.md` with demo data.
- [ ] Abby live: health `--live`, then one inspection with non-confidential test images.
- [ ] Approved Golden Reference for each panel type.
- [ ] Benchmark on approved ground-truthed images: exact label accuracy, false PASS (must be 0), false FAIL, REVIEW rate.
- [ ] IT security and data-protection approval; Quality approval of SOP and reviewer list.
