# ABB PanelSight Phase 1: Implementation Report

Generated: 2026-12-15. Scope: Common Inspection Engine only (no Django, no GUI, no Golden
Reference database, no comparison engine, no PASS/FAIL).

## Phase 2 implementation update (2026-12-15)

The Django Inspection Setup foundation is implemented in `panelsight/` and `webapp/` while
preserving the Phase 1 engine. This update supersedes the Phase 1-only scope statement above.

### Implemented

- Django project and default Inspection Setup page, responsive ABB-inspired layout, shared sidebar,
  and disabled upcoming modules.
- SQLite projects with UUID identifiers, case-insensitive uniqueness, archive-only removal, and
  preserved references for archived projects.
- Session-bound, idempotency-keyed generation drafts; Phase 1 image validation and orientation
  correction; server-side manual crop; and a single `InspectionEngine.inspect_sync()` request on
  explicit Generate.
- Browser camera selection and capture with stream teardown; canvas crop selection, reset,
  confirmation, and preview; upload, replace, and clear.
- Structured observation review, label/status correction with revision checks and an audit trail,
  read-only coordinates, and local OpenCV overlay regeneration without ABBY calls.
- Submission checks for unresolved OCR, boxes, row visibility, unassigned ferrules, duplicate
  Device Class, and archived projects.
- Atomic reference storage under `Inspection History/<Project>/<Device Class>/{Images,Metadata}`;
  preserves full source, canonical lossless crop, annotation, and app-level JSON metadata.
- CSRF-protected endpoints, session ownership checks, path containment, migrations, and a
  `cleanup_drafts` command.

### Models and storage

`Project`, `GenerationDraft`, and `GoldenReference` are defined in
[`webapp/models.py`](webapp/models.py), with migration `webapp/migrations/0001_initial.py`.
SQLite lives at `data/panelsight.sqlite3`; temporary images are below `data/drafts/`; submitted
references live below `Inspection History/`. `panelsight.golden_reference.v1` wraps the original
`panelsight.perception.v1` engine result without changing the Phase 1 contract.

### Installation and startup

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
.\.venv\Scripts\python.exe -m pytest -q
```

Do not overwrite `.env`. Camera access uses a secure browser context such as localhost or HTTPS.
Authentication and network deployment hardening remain out of scope.

### Verification and limitations

- Fresh Phase 1 baseline: **blocked before collection**. `.venv` points to the missing
  `C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe`; `py -0p` reports no
  installed Python interpreters. The 118 passed / 2 skipped result later in this report is a
  historical Phase 1 run, not a fresh baseline for this update.
- Phase 2 pytest coverage has been added in `tests/test_webapp.py` but **was not executed** because
  this workspace has no Python interpreter. No test-pass claim is made.
- Live ABBY extraction and physical camera capture were not exercised. Mocked tests do not prove AI
  accuracy; camera permissions, device switching, and EXIF-oriented crops need manual verification.
- This is a local, unauthenticated MVP and is not ready for multi-user or network deployment.

## 1. Summary of implemented functionality

- One reusable perception service: `InspectionEngine` with an async `inspect()`, a sync
  `inspect_sync()`, and bounded `inspect_batch()` / `inspect_batch_sync()`.
- Input as a file path, bytes, a Pillow image, or a NumPy array (explicit color space required).
- Image validation and preprocessing: formats, size and pixel limits, corruption detection,
  EXIF orientation, grayscale, 16-bit and alpha handling, aspect-preserving downscale only when
  needed, JPEG q88 with 4:4:4 chroma, SHA-256, provisional blur and exposure warnings, recorded
  transformations.
- `AbbyClient`: shared `httpx.AsyncClient`, configurable auth, endpoint and model, the verified
  ABBY `file` image part, JSON mode with one explicit-rejection fallback, response, usage and
  finish-reason extraction, truncation detection, bounded exponential backoff with jitter,
  `Retry-After`, per-request timeout and total deadline, a shared concurrency semaphore, no
  retries for auth, model or request errors, and secret redaction.
- Compact versioned prompts (`extract.v1`, `verify.v1`); image text is declared as data.
- Two-layer schemas: lenient provider models and the strict application result
  `panelsight.perception.v1`.
- Semantic validation that keeps every record and flags problems. Boxes are never fabricated or
  swapped.
- Coordinate conversion from normalized YX 0-1000 to half-open XY pixels of the original image,
  with floor/ceil so boxes never shrink.
- Deterministic left-to-right sorting per row, and observation IDs DEVICE, DEVICE_ID, Unn, Lnn, Xnn.
- Deterministic assessment: duplicates, device-ID overlap, spatial row consistency, missing or
  multiple devices, empty, hidden or partial rows, model-reported issues, truncation.
- OpenCV annotation scaled to the image resolution, labels placed outside text boxes, and
  regeneration from `metadata.json` without AI.
- Optional adaptive targeted verification: padded, marked crops; concurrent and bounded calls;
  deterministic merge rules; provenance preserved; conflicts become `ambiguous`.
- Atomic, collision-safe export (original, exact source bytes, annotated, metadata, metrics,
  error). Metrics are measured, and token usage is recorded only as provider-reported.
- CLI: `check-config`, `check-api`, `inspect`, `batch`, `annotate`, `evaluate`, with defined exit codes.
- Benchmark module for accuracy against manually verified ground truth (one-to-one IoU matching).

## 2. Project structure

```text
ABB_PanelSight/
├── inspection_engine/
│   ├── __init__.py
│   ├── __main__.py
│   ├── abby_client.py
│   ├── annotation.py
│   ├── cli.py
│   ├── config.py
│   ├── coordinates.py
│   ├── engine.py
│   ├── evaluation.py
│   ├── exceptions.py
│   ├── exporter.py
│   ├── image_processing.py
│   ├── metrics.py
│   ├── prompts.py
│   ├── redaction.py
│   ├── schemas.py
│   ├── sorting.py
│   ├── validation.py
│   └── verification.py
├── output/
│   └── .gitkeep
├── test_images/
│   └── README.md
├── tests/
│   ├── fixtures/
│   │   ├── synthetic_device.png
│   │   ├── synthetic_ground_truth.json
│   │   └── synthetic_response.json
│   ├── integration/
│   │   ├── __init__.py
│   │   └── test_live_abby.py
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_abby_client.py
│   ├── test_annotation.py
│   ├── test_cli.py
│   ├── test_config.py
│   ├── test_coordinates.py
│   ├── test_engine.py
│   ├── test_evaluation.py
│   ├── test_exporter.py
│   ├── test_fixtures.py
│   ├── test_image_processing.py
│   ├── test_schemas.py
│   ├── test_sorting.py
│   ├── test_validation.py
│   └── test_verification.py
├── .env.example
├── .gitignore
├── IMPLEMENTATION_REPORT.md
├── README.md
├── pyproject.toml
├── requirements-dev.txt
└── requirements.txt
```

## 3. Workflow

```text
Cropped image -> load_image (validate, EXIF, RGB, hash) -> preprocess (resize if needed, JPEG,
quality) -> AbbyClient.complete (1 request) -> parse_model_json -> build_extraction (schema +
semantic checks, coordinate conversion) -> sort_and_number -> [verify_observations] -> assess
-> annotate -> PerceptionResult (+ export_inspection)
```

`inspect()` never raises for image-level failures. It returns `status=ERROR` with an error code
(`image_invalid`, `abby_auth_error`, `abby_model_error`, `abby_rate_limited`, `abby_timeout`,
`abby_network_error`, `abby_response_truncated`, `response_parse_error`, `deadline_exceeded`,
`internal_error`, and others).

## 4. ABBY integration (confirmed from the reference repository)

- `POST https://api.abby.abb.com/api/v1/chat/completions`, `Authorization: Bearer <key>` (configurable).
- Body: `model`, `temperature`, `max_tokens`, `messages` = [system text, user [text part, image part]],
  `response_format: {"type": "json_object"}`.
- Image part: `{"type": "file", "url": <raw base64>, "mime_type": "image/jpeg", "media_type":
  "image/jpeg", "filename": "device.jpg"}`. The MIME type and filename always match the encoded JPEG.
- Response: `choices[0].message.content` (string or list of text parts), `choices[0].finish_reason`,
  `usage.prompt_tokens / completion_tokens / total_tokens` (+ `prompt_tokens_details.cached_tokens`,
  `completion_tokens_details.reasoning_tokens` if present).
- Retryable: timeouts, network errors, 408/409/425/429/5xx (except 501/505), and empty responses.
  Not retried: 401/403, model errors, other 4xx, truncation.
- From the reference: kept the `abby_file` part, JSON-mode handling, error-message extraction and
  usage parsing. Not carried over: the image-format probing (hundreds of variants), the
  Tkinter GUI, the monolithic structure, mutable global capability state, `pandas`, and model
  auto-switching.

## 5. Gateway capabilities

| Capability | Status | Behaviour |
| --- | --- | --- |
| /api/v1/chat/completions, `file` image part, `json_object` | Verified in reference repo | Used |
| JSON mode rejection fallback | Implemented | Once, only on an explicit JSON-mode error message |
| Strict `json_schema` | Unverified | Disabled by default (ABBY_STRICT_SCHEMA) |
| Native Gemini `response_schema` | Not assumed | Never sent |
| `reasoning_effort` (thinking level) | Unverified | Sent only if ABBY_REASONING_EFFORT is set |
| Thinking budget | Unverified | Not implemented |
| Implicit caching / cached-token metrics | Unverified | Stable prompt prefix; recorded only if reported |
| Explicit caching | Unsupported (no documented ABBY endpoint) | Not implemented |

No public ABBY gateway documentation for these optional capabilities was found during
implementation (internal search returned only general ABBY pages). They remain unverified until
tested against the live gateway with `ABBY_STRICT_SCHEMA=true` or `ABBY_REASONING_EFFORT=low`.

## 6. Required .env

Minimum: `ABBY_API_KEY=<your key>`. All other values default to the specification. See
`.env.example` and README section 3.

## 7. Windows PowerShell installation

```powershell
cd ABB_PanelSight
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
Copy-Item .env.example .env   # then set ABBY_API_KEY
python -m inspection_engine check-config
python -m inspection_engine check-api
```

## 8. Inspect commands

```powershell
python -m inspection_engine inspect --image "test_images\device.jpg"
python -m inspection_engine inspect --image "test_images\device.jpg" --verify
python -m inspection_engine batch --input "test_images"
python -m inspection_engine annotate --image "<run>\<img>\original.jpg" --metadata "<run>\<img>\metadata.json"
```

## 9. Actual automated test results (offline)

Environment: Linux sandbox, Python 3.12.7, httpx 0.29.0, pydantic 2.12.4, OpenCV 4.11.0,
NumPy 1.26.4, Pillow 11.3.0, pytest 9.1.1. Command: `python -m pytest -q`.

```text
118 passed, 2 skipped in 1.35s   (no warnings)
```

| Test file | Passed |
| --- | --- |
| test_abby_client.py | 20 |
| test_validation.py | 18 |
| test_engine.py | 15 |
| test_coordinates.py | 9 |
| test_image_processing.py | 9 |
| test_config.py | 8 |
| test_exporter.py | 7 |
| test_verification.py | 7 |
| test_annotation.py | 6 |
| test_cli.py | 6 |
| test_schemas.py | 4 |
| test_sorting.py | 4 |
| test_evaluation.py | 3 |
| test_fixtures.py | 2 |
| integration/test_live_abby.py | 2 skipped (opt-in live tests) |

Covered: valid and malformed JSON, empty and truncated responses, missing device, multiple
devices, no ferrules, unreadable, unassigned and occluded ferrules, duplicates, inverted,
out-of-range and wrong-length boxes, portrait and landscape conversion, resized mapping, EXIF
orientation, left-to-right sorting, exact OCR characters, 401, 429 with Retry-After, 5xx, retry
exhaustion, timeouts, network errors, JSON-mode rejection, concurrency limits (client and batch),
conflicting and partially failing verification, annotation pixel correctness, original-image
preservation, export collisions, secret redaction (logs, errors, exported files), and CLI exit codes.

Additional checks run:
- CLI without a key: `check-config`, `inspect` and `check-api` exit 2 with clear messages.
- `check-api` with a dummy key in the sandbox (no ABBY network): exit 5, `abby_network_error`
  after 1 bounded retry, key not present in output.
- End-to-end run through the real `AbbyClient` over an httpx mock transport (primary extraction
  + 1 verification call), with export verified.

These are mocked tests. They show that the pipeline logic is correct, not AI detection accuracy.

## 10. Example metadata (mock gateway, synthetic image, `--verify`; abbreviated)

```json
{
  "schema_version": "panelsight.perception.v1",
  "inspection_id": "a73a42f4f3f44d4ab73f993182cc12e7",
  "timestamp": "2026-12-15T09:18:27.535+00:00",
  "status": "COMPLETE",
  "image": {
    "name": "synthetic_device.png",
    "sha256": "352fc3d31de6c1ea18d27f6f1d5fe850f97d7258e8100a6aac6dfeeaf19e6cd8",
    "source_format": null,
    "original_width": 900,
    "original_height": 600,
    "sent_width": 900,
    "sent_height": 600,
    "scale_x": 1.0,
    "scale_y": 1.0,
    "exif_orientation": null,
    "transforms": ["jpeg_encode:q88:444"]
  },
  "coordinates": {
    "ai_box": "[y_min, x_min, y_max, x_max] normalized 0-1000 relative to the sent image",
    "box_px": "[x_min, y_min, x_max, y_max] integer pixels, half-open, orientation-corrected original image",
    "sort_order": "upper and lower rows independently left-to-right by box center x"
  },
  "device": {
    "obs_id": "DEVICE",
    "name": "VMR",
    "status": "ok",
    "box_px": [252, 150, 648, 450],
    "box_ai": [250.0, 280.0, 750.0, 720.0],
    "needs_review": false
  },
  "device_id": {
    "obs_id": "DEVICE_ID",
    "text": "BAR1",
    "status": "ok",
    "box_px": [378, 270, 522, 321],
    "needs_review": false
  },
  "upper": [
    {
      "obs_id": "U01",
      "row": "upper",
      "text": "-BAR1-L1",
      "status": "ok",
      "box_px": [297, 30, 360, 120],
      "box_ai": [50.0, 330.0, 200.0, 400.0],
      "needs_review": false
    },
    "... U02, U03 omitted"
  ],
  "lower": [
    {
      "obs_id": "L01",
      "row": "lower",
      "text": "-BAR1-11",
      "status": "ok",
      "box_px": [297, 480, 360, 570],
      "needs_review": false
    },
    {
      "obs_id": "L02",
      "kind": "ferrule",
      "row": "lower",
      "text": "-BAR1-12",
      "status": "ok",
      "box_px": [414, 480, 477, 570],
      "box_ai": [800.0, 460.0, 950.0, 530.0],
      "raw_box": [800, 460, 950, 530],
      "box_valid": true,
      "candidates": [],
      "extraction_flags": [],
      "issues": ["verification_resolved"],
      "needs_review": false,
      "provenance": {
        "source": "primary_extraction",
        "primary_text": null,
        "primary_status": "unreadable",
        "verification": {
          "outcome": "resolved",
          "reason": null,
          "response_text": "-BAR1-12",
          "response_status": "ok",
          "error": null,
          "crop_box_px": [376, 426, 515, 600],
          "latency_s": 0.0023,
          "prompt_version": "verify.v1"
        }
      }
    }
  ],
  "unassigned": [],
  "rows": {
    "upper": "present",
    "lower": "present"
  },
  "issues": [
    {
      "code": "verification_resolved",
      "severity": "info",
      "message": "verification_resolved",
      "obs_id": "L02"
    }
  ],
  "image_quality": {
    "blur_score": 468.17,
    "mean_brightness": 211.93,
    "clipped_fraction": 0.0637,
    "dark_fraction": 0.0024,
    "warnings": [],
    "thresholds_provisional": true
  },
  "verification": {
    "enabled": true,
    "candidates": 1,
    "calls": 1,
    "resolved": 1,
    "confirmed": 0,
    "conflicts": 0,
    "unresolved": 0,
    "failed": 0,
    "skipped": 0
  },
  "provider": {
    "name": "ABBY",
    "model": "gemini-3.8-flash",
    "endpoint_path": "/api/v1/chat/completions",
    "prompt_version": "extract.v1",
    "verify_prompt_version": "verify.v1",
    "json_mode_used": true,
    "strict_schema_used": false,
    "reasoning_effort": null,
    "response_model": "gemini-3.8-flash",
    "finish_reason": "stop"
  },
  "metrics": {
    "image_load_s": 0.009904,
    "preprocess_s": 0.014719,
    "primary_api_s": 0.00136,
    "json_parse_s": 3.1e-05,
    "coordinates_s": 0.000305,
    "verification_api_s": 0.002448,
    "annotation_s": 0.000503,
    "export_s": null,
    "total_s": 0.03193,
    "api_requests": 2,
    "retries": 0,
    "verification_calls": 1,
    "input_tokens": 2900,
    "output_tokens": 620,
    "cached_tokens": null,
    "reasoning_tokens": null,
    "total_tokens": 3520,
    "token_usage_source": "provider_reported"
  },
  "error": null
}
```

Note: `metadata.json` stores `export_s = null` because a file cannot contain its own write time.
The measured export time is in `metrics.json`.

## 11. Known limitations

- Live ABBY connectivity, real-image extraction quality, latency and token usage have **not**
  been validated: the build sandbox has no access to the ABBY gateway, and no authorised
  industrial images were available. Run `check-api`, then `inspect` and `batch` on authorised images.
- Detection and OCR accuracy depend entirely on the model. The engine flags problems but cannot
  find ferrules the model misses. Recall must be measured with `evaluate` on real ground truth.
- Image-quality thresholds and DUPLICATE_IOU / COORD_TOLERANCE are provisional and need calibration.
- Upper/lower consistency checks are spatial heuristics based on the device center and row medians.
  Unusual layouts (for example, side-entry wiring) may be flagged for review.
- Verification uses crop-only context. The optional numbered full-image context and the bounded
  full-image re-analysis are not implemented: observations without usable boxes go to human review.
- Hershey fonts render ASCII only. Non-ASCII characters show as `?` in the annotation; metadata
  keeps the exact text and flags `non_ascii_text`.
- Developed and tested on Linux / Python 3.12. The code uses Python 3.11-compatible syntax and
  only cross-platform libraries, but it has not been executed on Windows / 3.11 in this environment.

## 12. Assumptions and deviations

- Added modules `redaction.py` (secret masking) and `evaluation.py` (benchmark), plus `tests/integration/`,
  `test_cli.py` and `test_fixtures.py`.
- `opencv-python-headless` is used instead of `opencv-python` (no GUI is needed; it is smaller and safer).
- The JSON-mode rejection state is kept per client instance, never globally.
- Added row states (`rows`), a `devices` count and an `issues` list to the provider JSON, to tell
  empty, hidden and uncertain rows apart and to detect multiple devices.
- Inverted boxes are rejected, not swapped. Values slightly outside 0-1000 (within COORD_TOLERANCE)
  are clamped and flagged as `info`.
- Image-quality warnings are informational and do not change the status (thresholds are uncalibrated).
- A status of `ok` with a null ID is corrected to `unreadable`. `unreadable` with text becomes
  `ambiguous`. Both corrections are flagged.
- Pillow `optimize=True` JPEG encoding is not used: it failed on high-entropy images during testing.
- ABBY_TOTAL_DEADLINE_S (300 s), ABBY_JSON_MODE_FALLBACK, ABBY_CA_BUNDLE and the verification
  settings are additional configuration keys.

## 13. Readiness for Phase 2 (Inspection Setup)

Ready to integrate, pending live validation:
- Import surface: `InspectionEngine`, `InspectionOptions`, `PerceptionResult`, `load_settings`.
- `inspect_sync()` suits synchronous Django views. Async views or workers can share one engine
  via `async with`.
- `PerceptionResult` is a versioned pydantic model (`panelsight.perception.v1`) that can be stored
  directly as JSON and reloaded with `PerceptionResult.model_validate()`. It suits Golden Reference
  drafts (human review of NEEDS_REVIEW items) and the later deterministic comparison engine.
- Annotations can be regenerated from stored metadata after human edits without calling ABBY.

Before production use: run `check-api`, then build a representative ground-truth set, run
`evaluate`, calibrate thresholds, and decide whether to enable verification by default.

## 14. Phase 3: Image Preparation and Inspect

The Django application now provides `/inspect/` for the independent associate inspection step.
Active projects and integrity-checked Golden References are loaded from the existing registry;
reference choices expose only the reference ID and Device Class. The associate supplies a Panel
ID and Associate Name, uploads or captures an image, confirms the manual crop, and explicitly
starts perception. The same Phase 2 image decoding, crop creation, camera/crop controls, and
`InspectionEngine` service are reused.

Inspection drafts are session-bound and revisioned. The UI presents device and four-column upper
and lower ferrule observations, unassigned observations, coordinates, warnings, and processing
status. Only device name, device ID, and assigned upper/lower ferrule text may be edited. Original
AI metadata remains intact; manual corrections record the AI value, prior and new reviewed value,
associate, time, revision, and source. OpenCV annotations are regenerated locally from the
canonical crop. Reanalysis is explicit and retains a processing-history snapshot.

Submission preserves an exact Golden Reference foreign key, version, metadata digest and image
digest. It writes the original source, canonical PNG crop, annotation, and
`panelsight.inspection.v1` metadata into the Phase 2 class folder using unique attempt and
inspection IDs. A database-backed sequence allocates attempts by exact reference and Panel ID;
the Inspection row and submitted-draft transition commit together after atomic file writes. Failed
publishes clean up newly written files. Submitted records are marked `PENDING_COMPARISON`; there is
no comparison, pass/fail evaluation, or Phase 4 implementation in this release.

### Phase 3 verification

The new offline tests cover minimal reference listing and archive rejection, cropped upload and
session isolation, OCR-only correction audit, total-error submission blocking, and a successful
`NEEDS_REVIEW` submission with reference digest and attempt binding. Targeted web tests pass
(12 passed). The full offline suite reports 129 passed, 2 skipped, and 1 failed. The failure is the
pre-existing `test_checked_in_fixture_matches_generator` mismatch between the checked-in synthetic
image and its test generator; the same failure was present before Phase 3.

Live ABBY calls and physical camera capture were not exercised by automated tests. ABBY is invoked
only on the associate's explicit Inspect or Reanalyse action; browser refresh restores a draft
without triggering another call.

<<<<<<< HEAD
## Phase 4 integration and verification

### Delivered implementation

The supplied Opus archive was validated and integrated into the existing application. The standalone comparison package validates exact evidence binding, normalizes device-relative coordinates, supports validated ORB/RANSAC registration, and uses monotonic spatial dynamic programming before comparing labels. It produces versioned PASS, FAIL, REVIEW and ERROR results with evidence, localization and uncertainty diagnostics.

The Django adapter invokes comparison after inspection publication. It preserves submitted evidence, supports retries and historical archived projects, and retains result revisions. Atomic file publication, a database claim, unique constraints and hash checks guard against duplicate or inconsistent results. Migration 0005_comparison_results was applied after a verified SQLite backup at data/backups/panelsight_before_phase4_20261216T075939Z_5d8fc4de.sqlite3. No historical backfill or database reset was performed.

### Integration findings

The delivered adapter and migration required reconciliation with the local Phase 3 submission lifecycle, model and storage paths. The integration strengthened validation of immutable perception and correction provenance, spatial and device uncertainty, and evidence hashes. Missing AI detections are classified as suspected missing because the available evidence does not independently establish physical absence. Tests expecting confirmed absence were updated accordingly. New regression coverage exercises concurrent claims, repeated submission, failure and retry, file recovery, configuration revisions and archived references.

The original fixture equality test failed before integration under OpenCV 5.1. It now checks the exact non-text layout and bounded glyph differences across supported OpenCV renderers. The checked-in image and application evidence were unchanged.

### Verification

- Full offline suite after integration and fixture test repair — 288 passed, 2 skipped.
- Phase 4 suite — 158 passed.
- Django system checks and migration consistency checks passed. The migration plan was empty after applying 0005.
- The pending command completed with 0 inspections in the local database.
- The synthetic evaluation with 90 scenarios reported 85.56% overall status accuracy, 0% false PASS, 0% false FAIL, and 36.67% REVIEW. Median comparison time was 15.969 ms and p95 was 48.929 ms on this run. These are synthetic, environment-specific measurements. Thirteen expected FAIL scenarios became REVIEW, including ten missing-detection scenarios. No manufacturing accuracy claim follows from these figures.
- Live ABBY calls, physical camera capture and representative industrial validation were not performed. The two skipped tests are opt-in.

### Readiness

The versioned result schema, original evidence links, per-position results and localization records provide a foundation for Phase 5. The result and panel summary service interfaces are documented in Docs/Docs4.md. No Phase 5 pages were added. Industrial calibration and validation remain necessary before operational use.

### File inventory

New comparison package

- comparison_engine/__init__.py
- comparison_engine/__main__.py
- comparison_engine/alignment.py
- comparison_engine/classification.py
- comparison_engine/cli.py
- comparison_engine/config.py
- comparison_engine/corrections.py
- comparison_engine/engine.py
- comparison_engine/evaluation.py
- comparison_engine/examples.py
- comparison_engine/exceptions.py
- comparison_engine/geometry.py
- comparison_engine/input_validation.py
- comparison_engine/labels.py
- comparison_engine/localization.py
- comparison_engine/matching.py
- comparison_engine/schemas.py
- comparison_engine/synthetic.py
- comparison_engine/uncertainty.py

New tests

- tests/comparison/__init__.py
- tests/comparison/conftest.py
- tests/comparison/helpers.py
- tests/comparison/test_alignment.py
- tests/comparison/test_classification.py
- tests/comparison/test_cli_and_evaluation.py
- tests/comparison/test_comparison_engine.py
- tests/comparison/test_comparison_integration.py
- tests/comparison/test_geometry.py
- tests/comparison/test_input_validation.py
- tests/comparison/test_labels.py
- tests/comparison/test_localization.py
- tests/comparison/test_matching.py
- tests/comparison/test_migration.py
- tests/comparison/test_safety.py
- tests/comparison/test_uncertainty.py

New Django files

- webapp/services/comparison.py
- webapp/management/commands/compare_inspections.py
- webapp/migrations/0005_comparison_results.py

Modified existing files

- .gitignore
- panelsight/settings.py
- pyproject.toml
- webapp/models.py
- webapp/inspection_views.py
- webapp/static/webapp/js/inspection_workflow.js
- tests/test_inspections.py
- tests/test_fixtures.py
- Docs/Docs4.md
- README.md
- IMPLEMENTATION_REPORT.md

## Phase 5 — Inspection Result and Review

### Delivery

The third sidebar page now provides project and reference selection, panel search, status filters, a filtered summary, and paginated device inspection results. Every status has a dedicated review page. The report includes the exact canonical crops, device information, upper and lower correspondence, extra and unassigned observations, confirmed defects, attention and processing issues, and links to physical attempts and comparison revisions.

Results use the highest physical attempt number per exact reference and panel by default. All Attempts is available explicitly. Status filtering follows attempt selection. Database ordering places FAIL first, REVIEW second, ERROR and pending next, and PASS last. Submission time and UUID break ties. Counts describe device inspections or the selected class, with no whole-panel acceptance claim.

### Reused comparison components

Phase 5 uses the persisted `Inspection.current_comparison` and `ComparisonResult` relationships, the Phase 4 typed schema, evidence validation, comparison service, and localization records. The shared localization geometry helper also serves the OpenCV drawing function. Review uses SVG overlays on validated canonical crops. Red marks confirmed defects, yellow marks attention, blue marks reference context, and dashed lines mark projected positions. Identical rectangles are grouped while preserving linked issues. Original mode, finding selection, zoom, pan, reset, and enlargement are available.

The read-only loader checks result identity, status, schema, versions, evidence digests, and report hashes. Invalid reports appear as ERROR. Image checks run when a report is opened. A failed check produces an unavailable-evidence state. An explicit CSRF-protected POST retries through the Phase 4 service and its existing claim and idempotency controls. Review makes no ABBY calls.

### Files

New files

- `Docs/Docs5.md`
- `tests/test_inspection_review.py`
- `webapp/review_views.py`
- `webapp/services/review.py`
- `webapp/services/review_presentation.py`
- `webapp/static/webapp/js/review_workflow.js`
- `webapp/templates/webapp/inspection_results.html`
- `webapp/templates/webapp/inspection_review.html`
- `webapp/templates/webapp/_review_issues.html`
- `webapp/templates/webapp/_review_table.html`
- `webapp/templates/webapp/_review_viewer.html`

Modified files

- `.gitignore`
- `comparison_engine/localization.py`
- `webapp/urls.py`
- `webapp/static/webapp/css/app.css`
- `webapp/templates/webapp/base.html`
- `webapp/templates/webapp/image_preparation_inspect.html`
- `README.md`
- `IMPLEMENTATION_REPORT.md`

### Verification

- Baseline offline suite before Phase 5 — 288 passed, 2 skipped.
- Phase 5 review suite — 21 passed.
- Full offline regression after Phase 5 — 309 passed, 2 skipped.
- Django system checks and migration consistency checks passed. No database migration was needed.
- JavaScript syntax and Git whitespace checks passed.
- A local browser check used isolated synthetic evidence to inspect results, a failed report, location highlighting, original mode, and enlargement.

The regression suite covers the existing Phase 1–4 functionality. Phase 5 tests cover filtering, ordering, pagination, attempt and revision identity, status inconsistencies, canonical evidence, mixed findings, extra observations, escaping, CSRF, and explicit retry. Synthetic tests do not establish industrial accuracy.

### Security and performance

The list streams current report payloads for integrity validation, filters and sorts in the database, and paginates at 25 records. Compact headers and report-file digests use bounded caches. Images are validated on demand and overlays are rendered in the browser without writing evidence. The initial integrity scan can be slower for large projects.

Paths remain inside controlled evidence folders. UUIDs and project relationships are validated, templates escape untrusted text, and image responses use private no-store and nosniff headers. The existing local application has no authentication or role authorization. Deployment beyond localhost requires appropriate access controls and TLS.

### Startup and manual validation

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/results/`. On authorized representative images, verify label readability, physical alignment, reviewer interaction, and the site's comparison thresholds. Live ABBY, camera hardware, and manufacturing acceptance were not validated in this phase.

### Phase 6 readiness

The review page and immutable attempt and revision links provide a foundation for the future Inspection History page. Phase 6 and Phase 7 remain outside this implementation. Existing evidence and database records were preserved. No branch, push, pull request, or archive was created.

## Phase 6 — Inspection History

### Delivery and architecture

The fourth sidebar page opens a read-only evidence browser. It includes active and archived projects, exact Golden Reference selection, and Images, Metadata, and Comparisons folders. All physical attempts and comparison revisions remain accessible. Folder search and pagination use database queries. Uncompared attempts have a separate paginated section.

The browser reuses the existing project, reference, inspection, and comparison models, storage resolution, Phase 4 evidence hashes, and Phase 5 report validation and presentation. History links open the exact revision in a read-only review context with a safe return to the selected folder. Missing or corrupt exports remain distinct from validated database snapshots.

Images preserve their source, canonical, or annotation role and link to the metadata of the same record. Metadata offers formatted, expandable JSON, copy, and original-byte downloads. Image previews support zoom and enlargement. Downloads stream verified original bytes.

### Files

New files

- `webapp/history_views.py`
- `webapp/services/history.py`
- `webapp/static/webapp/js/history_workflow.js`
- `webapp/templates/webapp/_history_controls.html`
- `webapp/templates/webapp/_history_breadcrumb.html`
- `webapp/templates/webapp/inspection_history.html`
- `webapp/templates/webapp/history_directory.html`
- `webapp/templates/webapp/history_folder.html`
- `webapp/templates/webapp/history_item.html`
- `webapp/templates/webapp/history_error.html`
- `tests/test_inspection_history.py`
- `Docs/Docs6.md`

Modified files

- `.gitignore`
- `webapp/urls.py`
- `webapp/review_views.py`
- `webapp/services/review.py`
- `webapp/templates/webapp/base.html`
- `webapp/templates/webapp/inspection_review.html`
- `webapp/static/webapp/css/app.css`
- `tests/test_inspection_review.py`
- `README.md`
- `IMPLEMENTATION_REPORT.md`

### Integrity and preservation

Only registered records are browsed. UUID relationships, role allowlists, path containment, image formats and limits, metadata identity, and available hashes are checked. Listings use existence checks and label files unchecked until opened. Downloads use safe filenames, private no-store caching, and nosniff headers. History never creates, repairs, deletes, or recomputes evidence. The existing draft cleanup command was tested against archived submitted evidence.

No database changes, migrations, new dependencies, or additional AI requests were required. The local database inspection found no projects, references, inspections, or comparisons, and the configured history root did not yet exist. Verification used isolated synthetic evidence.

### Verification

- Baseline Phase 1–5 offline suite — 309 passed, 2 skipped.
- Phase 6 suite — 18 passed, 1 skipped, 8 subtests passed.
- Full Phase 1–6 offline suite — 327 passed, 3 skipped, 8 subtests passed.
- Two live ABBY tests are opt-in. The physical symlink test skipped because local privileges were unavailable. A simulated junction escape test passed.
- Django system and migration checks and JavaScript syntax checks passed.
- A synthetic browser session verified archived project selection, image and metadata previews, folder navigation, and read-only comparison review.

### Startup and limitations

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest -q -rs --basetemp .pytest-tmp-phase6-verified
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/history/`. Verify representative authorized evidence, clipboard access, zoom, and the actual workstation's filesystem permissions. The application has no authenticated role authorization. Keep it on localhost until deployment controls are in place. Live ABBY and industrial acceptance were not tested.

### Phase 7 readiness

The indexed evidence browser and exact revision links provide a foundation for future validation work. Phase 7 remains outside scope. Existing project records and evidence were preserved.
=======
sk-eyJ0eXAiOiAiSldUIiwgImFsZyI6ICJFUzI1NiIsICJraWQiOiAiaHR0cHM6Ly9wcm9kLWFiYnkta2V5dmF1bHQudmF1bHQuYXp1cmUubmV0L2tleXMvQVBJS0VZLVNJR05JTkctS0VZLVBST0QvNDJjN2NiYTZlZDZjNGMwNDk5MGQ0ZGExZTUwZmNiNjQifQ.eyJhcHBsaWNhdGlvbl9pZCI6ICI1NGNkNTA3NC1hNDc2LTQ4MzUtYmNkMy0zOGEyYzJhNGVhZWEiLCAianRpIjogIjgxZTlhY2M2LTEzZTYtNGY1OC1iZjM3LTk4NTgxZTZkNGIyOSIsICJleHAiOiAyMTA3OTM3MTg1fQ.LTWh_Wf6Rydj49AODjRLdDJ2XfPx1lwyO4T06ut12fq2xC7R7uX07vs9DbXcDDwK_Sb0Y0mypEgH49gy35ulrQ

