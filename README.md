# ABB PanelSight - Phase 1: Common Inspection Engine

A standalone, reusable visual perception engine for cropped images of industrial electrical
devices. It locates the device, extracts the device ID (OCR), all upper and lower connected
ferrules with their IDs, and bounding boxes for every observation. It returns validated
structured metadata (`panelsight.perception.v1`) and an OpenCV-annotated image.

Device names are supplied by the application or CLI operator. See the
[panel inspection workflow](Docs/Panel_Inspection_Workflow.md) for local setup and queue recovery.
The [hierarchical perception v2 engine](ADVANCED_INSPECTION_PHASE_01_REPORT.md)
supports multiple devices per crop. New references use v2 and existing references retain
their original schema.

## Authentication and access

Sign-in is required in every environment. Create accounts interactively with
`python manage.py create_user` and choose `ADMIN` or `INSPECTOR`. ADMIN accounts
can use Setup, Inspect, Results and History. INSPECTOR accounts can use Inspect
and their results. There are no default accounts or web registration. See the
[Phase 1.1 authentication report](Docs/Phase_1_1_Authentication.md) for permissions,
reset safeguards and verification.

Development generates a temporary Django secret when `PANELSIGHT_DJANGO_SECRET` is
unset, so sessions expire when the server restarts. Set a unique secret for stable
sessions and use the production settings for network deployments.

## Advanced inspection Phase 4

The application compares hierarchical references and inspections using deterministic spatial
and terminal evidence. See the [Phase 4 application guide](Docs/PHASE_04_APPLICATION_INTEGRATION.md)
for administrator review, reference versions, configuration and offline validation.

## Advanced inspection Phase 2 — spatial intelligence

The offline `spatial_engine` consumes saved v2 perception and produces separate spatial
evidence and reference-scoped terminal slot models. It makes no ABBY requests and does
not change the Django workflow. See the [Phase 2 guide](Docs/ADVANCED_INSPECTION_PHASE_02.md)
and [integration report](ADVANCED_INSPECTION_PHASE_02_INTEGRATION_REPORT.md).

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m spatial_engine --help
.\.venv\Scripts\python.exe -m pytest -q tests/test_spatial_geometry.py tests/test_spatial_association.py tests/test_terminal_slots.py tests/test_spatial_integration.py tests/test_spatial_hardening.py
```

Use a new output path for each CLI run. Thresholds are provisional and require validation
against representative, independently verified crops.

## Advanced inspection Phase 3 — adaptive verification

The opt-in `adaptive_verification` package runs targeted, budgeted verification
after the existing primary perception and spatial analysis. It preserves their
evidence and writes a separate verification record. See the
[Phase 3 guide](Docs/ADVANCED_INSPECTION_PHASE_03.md) and
[integration report](ADVANCED_INSPECTION_PHASE_03_INTEGRATION_REPORT.md).

```powershell
.\.venv\Scripts\python.exe -m adaptive_verification --help
.\.venv\Scripts\python.exe -m pytest -q tests/test_adaptive_verification.py
```

## Phase 3.5 advanced validation

The protected preview and CLI run the existing Phase 1–3 orchestration. Production
inspection continues to use v1. Preview results are never published to inspection
history or Golden References.

Enable the preview for a local validation session, sign in as an ADMIN, and open
**Advanced multi-device validation** from
the `/inspect/` page. Upload an original image or use the camera, confirm the
crop, select the profile, and explicitly authorize the ABBY request. The preview
shows the active v2 engine, all devices, independent upper and lower rows,
unassigned observations, exclusion decisions, usage and the wiring table.
Production inspection continues to use v1 and preview results are not published.

```powershell
$env:PANELSIGHT_ADVANCED_PREVIEW = "1"
.\.venv\Scripts\python.exe manage.py runserver
```

Prepare original-resolution crops from the repository images without calling ABBY.
The boxes use orientation-corrected pixel coordinates in `x0 y0 x1 y1` order.

```powershell
$root = Join-Path "output" ("phase35-" + [guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $root
$python = ".\.venv\Scripts\python.exe"
& $python -m inspection_engine.v2_cli crop --image assets/n-tbF2.jpg --box 145 1300 1950 2730 --output "$root/terminal.png"
& $python -m inspection_engine.v2_cli crop --image assets/mcbF11.jpg --box 740 770 1365 2850 --output "$root/mcb.png"
& $python -m inspection_engine.v2_cli crop --image assets/fuseF11.jpg --box 170 520 1960 3020 --output "$root/fuse.png"
```

The following commands send crops to ABBY. Run them only after authorization.
Each output directory must be new. Optional `--ground-truth` accepts an
independently verified v2 evaluation JSON file.

```powershell
& $python -m adaptive_verification.validation_cli inspect --image "$root/terminal.png" --profile terminal_block --output "$root/terminal-run" --allow-live
& $python -m adaptive_verification.validation_cli inspect --image "$root/mcb.png" --profile mcb --output "$root/mcb-run" --allow-live
& $python -m adaptive_verification.validation_cli inspect --image "$root/fuse.png" --profile fuse --output "$root/fuse-run" --allow-live
```

Replay saved evidence offline with
`& $python -m adaptive_verification.validation_cli diagnose --run "$root/terminal-run"`.
Each run includes `source.*` with the exact encoded input, orientation-corrected
`original.png`, `annotated.png`, `perception.json`, `spatial.json`,
`verification.json`, `summary_table.json`, `summary_table.md`, `exclusions.json`,
`metrics.json` and stage findings. Failed stages may be absent. The report contains
stage counts, source paths, review suggestions, usage and latency.
Accuracy metrics require independently verified ground truth. See the
[Phase 3.5 report](ADVANCED_INSPECTION_PHASE_03_5_REPORT.md) for limitations.

To apply an explicitly reviewed exclusion, create a JSON file using crop-relative,
half-open pixel coordinates. This example is illustrative and must be adjusted to
the actual crop before use.

```json
{
  "ignore_regions": [{
    "name": "bottom_rail_strip",
    "kind": "rail_strip",
    "box_px": [100, 800, 900, 850],
    "reason": "Non-target rail identification strip",
    "targets": ["device_label", "ferrule"],
    "device_ids": []
  }],
  "exclude_overlap": 0.85,
  "review_overlap": 0.10
}
```

Use `--exclusions path/to/config.json` on `inspect`, or paste the JSON into the
preview. Overlap is measured against each observation. Associated labels and
ferrules remain available for review; original evidence is retained. Omit the
configuration when no verified exclusion is available. A device-specific rule
can list internal observation IDs in `device_ids`.

Run the summary and preview tests without live requests.

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
& $python -m pytest -q tests/test_inspection_summary.py tests/test_advanced_validation.py
```

Principle: **AI for perception. Programming for deterministic processing. Humans for ambiguity resolution.**

Production Inspection Setup and Image Preparation use the shared v1 engine.
The protected validation interface uses the separate hierarchical v2 orchestration.

- AI provider: **ABBY** (ABB internal gateway) only. Default model: `gemini-3.8-flash`.
- No GPU, no local models, no direct Gemini/OpenAI SDKs, no agent frameworks.
- No PASS/FAIL classification in Phase 1.

---

## 1. Requirements

- Windows 10/11 laptop (Linux/macOS also work), Python 3.11 (3.12 also tested)
- ABB network or VPN access to `https://api.abby.abb.com`
- An ABBY API key

## 2. Installation (Windows PowerShell)

```powershell
cd ABB_PanelSight
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

If PowerShell blocks script activation, either run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call the venv Python directly:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements.txt` holds the runtime dependencies only (httpx, pydantic, opencv-python-headless,
numpy, Pillow, python-dotenv). `requirements-dev.txt` also installs pytest.

## 3. Configuration

```powershell
Copy-Item .env.example .env
notepad .env      # set ABBY_API_KEY=...
```

Only `ABBY_API_KEY` is mandatory. The engine reads `.env` from the current directory and never
modifies it. Process environment variables override `.env`. Importing the package and running
the offline tests does **not** require a key; the key is validated only when the live ABBY
client is created.

| Variable | Default | Purpose |
| --- | --- | --- |
| ABBY_API_KEY | (none) | ABBY credential (never logged or exported) |
| ABBY_BASE_URL | https://api.abby.abb.com | Gateway base URL (https only) |
| ABBY_CHAT_PATH | /api/v1/chat/completions | Chat completion path |
| ABBY_AUTH_HEADER / ABBY_AUTH_SCHEME | Authorization / Bearer | Use `x-api-key` and an empty scheme if required |
| ABBY_MODEL | gemini-3.8-flash | Model ID; never switched automatically |
| ABBY_JSON_MODE | true | Sends `response_format: {"type": "json_object"}` |
| ABBY_JSON_MODE_FALLBACK | true | If ABBY explicitly rejects JSON mode, retry once with prompt-only JSON |
| ABBY_STRICT_SCHEMA | false | Unverified: sends `json_schema` response format |
| ABBY_REASONING_EFFORT | (empty) | Unverified: sends `reasoning_effort` only if set |
| ABBY_TEMPERATURE | 0 | Sampling temperature |
| ABBY_MAX_OUTPUT_TOKENS | 4096 | Primary extraction output limit |
| ABBY_VERIFY_MAX_OUTPUT_TOKENS | 512 | Verification / API-check output limit |
| ABBY_MAX_CONCURRENCY | 3 | Max in-flight ABBY requests (shared limiter) and images in a batch |
| ABBY_MAX_RETRIES | 3 | Retries for transient failures (timeouts, 408/409/425/429/5xx, network) |
| ABBY_TIMEOUT_S | 120 | Per-request timeout |
| ABBY_TOTAL_DEADLINE_S | 300 | Total deadline per inspection (includes retries and verification) |
| ABBY_VERIFY_SSL | true | TLS verification (keep enabled) |
| ABBY_CA_BUNDLE | (empty) | Approved corporate CA bundle (PEM) |
| MAX_LONG_SIDE | 2048 | Downscale only if the long side is larger (never upscales) |
| JPEG_QUALITY | 88 | JPEG quality of the image sent to ABBY (4:4:4 chroma) |
| MAX_FILE_MB / MAX_PIXELS / MIN_SIDE_PX | 50 / 80,000,000 / 32 | Input safety limits |
| QUALITY_* | see .env.example | Provisional blur/exposure thresholds |
| COORD_TOLERANCE | 10 | Normalized units outside 0-1000 that are clamped (flagged) instead of rejected |
| DUPLICATE_IOU | 0.6 | IoU above which two detections are flagged as possible duplicates |
| VERIFY_MAX_CALLS / VERIFY_PADDING / VERIFY_UPSCALE_TO | 6 / 0.6 / 512 | Targeted verification limits |
| OUTPUT_DIR | output | Output root |
| EXPORT_SOURCE_BYTES | true | Also save the exact input file bytes |

Validate the configuration (no network):

```powershell
python -m inspection_engine check-config
```

## 4. Usage

```powershell
# Explicit live smoke test (synthetic, non-confidential image)
python -m inspection_engine check-api

# Inspect one cropped device image
python -m inspection_engine inspect --image "test_images\device.jpg"

# With optional adaptive targeted verification
python -m inspection_engine inspect --image "test_images\device.jpg" --verify

# Inspect all supported images in a folder (add --recursive for sub-folders)
python -m inspection_engine batch --input "test_images"

# Regenerate the annotation from metadata without calling ABBY
python -m inspection_engine annotate --image "output\run_...\device\original.jpg" --metadata "output\run_...\device\metadata.json"

# Benchmark against manually verified ground truth
python -m inspection_engine evaluate --ground-truth "ground_truth" --predictions "output\run_..."

# Offline tests (no key, no network)
python -m pytest -q
```

Global options: `--env-file PATH`, `-v/--verbose`. `inspect` also has `--json` (print full metadata)
and `--output DIR`.

Exit codes: `0` COMPLETE/success, `3` NEEDS_REVIEW, `4` ERROR result, `2` usage or configuration
error, `5` API check failed, `1` unexpected failure. No GUI windows or file pickers are opened.

## 5. Library usage (for Phase 2+)

```python
from inspection_engine import InspectionEngine, InspectionOptions, load_settings

settings = load_settings()

# Async, shared connection pool
async with InspectionEngine(settings) as engine:
    result = await engine.inspect("device.jpg", InspectionOptions(verify=True))

# Sync (CLI / synchronous Django view). Never call from inside a running event loop.
result = InspectionEngine(settings).inspect_sync("device.jpg")

result.perception        # PerceptionResult (pydantic) - result.to_dict() for JSON
result.annotated_bgr     # numpy BGR annotated image (or None on ERROR)
result.original_rgb      # orientation-corrected original (unmodified)
```

Accepted inputs: file path, image bytes, Pillow image, or a NumPy `uint8` array with an explicit
`InspectionOptions(color_space="RGB" | "BGR" | "RGBA" | "BGRA" | "GRAY")`.
`inspect()` never raises for per-image failures; it returns a result with `status=ERROR` and
`error.code`. Export is separate: `inspection_engine.exporter.export_inspection(result, run_dir, settings)`.
A custom client (anything with an async `complete(...)`) can be injected for testing.

## 6. Pipeline

```text
Cropped image -> validation -> preprocessing -> ABBY extraction (1 request) -> JSON parsing
-> schema + semantic validation -> coordinate conversion -> spatial sorting -> quality assessment
-> optional targeted verification -> OpenCV annotation -> structured result (+ export)
```

1. **Validation**: format (JPEG/PNG/BMP/TIFF/WEBP), size, pixel count (decompression-bomb safe),
   corruption, minimum side.
2. **Preprocessing**: EXIF orientation correction, RGB conversion (grayscale, 16-bit, alpha
   composited on white), aspect-preserving LANCZOS downscale only above `MAX_LONG_SIDE`, JPEG
   quality 88 with 4:4:4 chroma. No sharpening or thresholding. SHA-256 of the input bytes.
   Provisional blur, darkness and overexposure warnings.
3. **Extraction**: one request with a compact, versioned prompt (`extract.v1`) and the unannotated image.
4. **Validation**: every record is kept. Malformed boxes are never repaired by guessing (inverted
   boxes are rejected, not swapped). Statuses `ok | unreadable | ambiguous | occluded`; row states
   `present | empty | not_visible | partial`.
5. **Coordinates**: see section 7.
6. **Sorting**: upper and lower rows independently, left to right by box center x. OCR text is
   never used. Observation IDs: `DEVICE`, `DEVICE_ID`, `U01..`, `L01..`, `X01..` (unassigned).
   These identify observations only, not verified terminal positions.
7. **Assessment**: duplicates (IoU), device-ID overlap, spatial upper/lower consistency, missing
   device, multiple devices, empty/hidden/partial rows, model-reported issues, truncation.
8. **Targeted verification** (`--verify`, optional): see section 9.
9. **Annotation**: blue = device, cyan = device ID label, green = readable ferrule, yellow
   dashed with `!` = unreadable, occluded, ambiguous or needs review. Green means successful
   extraction only, never electrical correctness.

## 7. Coordinate contract

- **AI coordinates** (model output): `[y_min, x_min, y_max, x_max]`, normalized 0-1000,
  relative to the image sent to ABBY.
- **Canonical coordinates** (`box_px`): `[x_min, y_min, x_max, y_max]` integer pixels of the
  orientation-corrected original cropped image, half-open (`x_min <= x < x_max`).
- The sent image is a uniformly scaled copy, so normalized values map directly to the original:
  `x_min = floor(xmin/1000*W)`, `x_max = ceil(xmax/1000*W)` (same for y with H). Boxes never shrink.
- OpenCV draws from `(x_min, y_min)` to `(x_max-1, y_max-1)`.
- Both `box_ai` (validated model values) and `raw_box` (as returned) are stored for traceability.
- `image.scale_x/scale_y` (sent/original) are recorded for mapping to the sent image if needed.

## 8. Processing statuses

- `COMPLETE`: the pipeline finished with no unresolved known issues. This does **not** mean the
  device is correctly assembled or that every object was detected.
- `NEEDS_REVIEW`: valid partial results with at least one issue of severity `review`.
- `ERROR`: the pipeline could not produce observations (invalid image, gateway failure,
  unparseable response). Details in `error.code` / `error.message`.

Issue severities: `info` (does not affect status), `review`, `error`.

## 9. Adaptive targeted verification

Normal clear images need one ABBY request. With `--verify`, only observations that have a valid
box and unreadable or ambiguous text are verified:

- A padded crop of the original image, with a thin red marker drawn outside the box so the text
  stays visible; small crops are upscaled (bicubic) to about 512 px.
- A short OCR prompt (`verify.v1`) through the same client and concurrency limiter.
- Bounded by `VERIFY_MAX_CALLS`, the per-request timeout and the total inspection deadline.
- Deterministic merge: null primary + clear reading = `resolved`; same reading = `confirmed`;
  different reading = `conflict` (status `ambiguous`, both candidates kept); otherwise
  `unresolved` or `failed`. The primary reading is always preserved in `provenance`.
- Observations without a usable box are not cropped (`skipped: no_valid_box`); they stay for
  human review. Occluded observations are not verified.

## 10. Output files

```text
output/run_<UTC timestamp>_<id>/<image_name>/
    original.jpg     orientation-corrected original, no annotations
    source.<ext>     exact input bytes (EXPORT_SOURCE_BYTES=true)
    annotated.jpg    OpenCV overlay
    metadata.json    panelsight.perception.v1
    metrics.json     metrics including export time
    error.json       only for ERROR results
output/run_.../batch_summary.json   (batch only)
```

Writes are atomic (temp file + rename). Run folders are unique and existing files are never
overwritten; name collisions get `_2`, `_3`, and so on. Secrets are never written.

## 11. Metrics

Per inspection: image load, preprocessing, primary API, JSON parsing, coordinate conversion,
verification, annotation, export and total time; API requests (including retries), retries,
verification calls; input, output, cached, reasoning and total tokens only as reported by ABBY
(`null` otherwise, `token_usage_source` = `provider_reported | partially_reported | unavailable`).
Batch summary: totals by status, average and median latency, P95 (20+ images), first-image
(cold) vs warm average latency, total reported tokens, average API requests per image.

## 12. Gateway capabilities

| Capability | Status | Engine behaviour |
| --- | --- | --- |
| Chat completions at /api/v1/chat/completions | Verified (reference repo) | Used |
| `file` image part with raw base64 in `url` | Verified (reference repo, 2026-11-06) | Used |
| `response_format: json_object` | Verified (reference repo) | Used; one fallback if explicitly rejected |
| Strict `json_schema` response format | Unverified | Off (`ABBY_STRICT_SCHEMA=false`) |
| Native Gemini `response_schema` | Not assumed | Never sent |
| Thinking level (`reasoning_effort`) | Unverified | Sent only if `ABBY_REASONING_EFFORT` is set |
| Thinking budget | Unverified | Not implemented |
| Implicit context caching | Unverified | Static prompt prefix; cached tokens recorded only if reported |
| Explicit context caching | Unsupported (no documented endpoint) | Not implemented; Google endpoints never called |
| Token usage | Reported in reference repo | Recorded as reported |

Note: temperature 0 does not disable model reasoning. The prompt is short (well below typical
caching thresholds) and was not inflated to qualify for caching.

## 13. Accuracy benchmarking

Create one ground-truth JSON per image (pixel boxes in the orientation-corrected image):

```json
{"image": "device01.jpg",
 "device": {"name": "VMR", "id": "BAR1", "box": [252,150,648,450], "id_box": [378,270,522,321]},
 "upper": [{"id": "-BAR1-L1", "box": [297,30,360,120]}],
 "lower": [{"id": null, "box": [414,480,477,570]}]}
```

Then run `evaluate`. Reported: device detection accuracy, device-ID exact match, ferrule precision
and recall (greedy one-to-one IoU matching, default threshold 0.5), ferrule OCR exact match, mean
IoU, upper/lower assignment accuracy, unresolved-observation rate, average latency and API calls.
No scores are produced without real ground truth. Mocked tests do not measure AI accuracy.

## 14. Testing

```powershell
python -m pytest -q                       # offline: no key, no network
$env:PANELSIGHT_LIVE_TESTS="1"; python -m pytest tests/integration -q   # opt-in live tests
$env:PANELSIGHT_LIVE_IMAGE="test_images\device.jpg"                      # optional authorised image
```

## 15. Troubleshooting

| Symptom | Action |
| --- | --- |
| `abby_auth_error` (401/403) | Check ABBY_API_KEY, ABBY_AUTH_HEADER, ABBY_AUTH_SCHEME |
| HTTP 404 endpoint | Check ABBY_CHAT_PATH |
| `abby_model_error` | Use the exact model ID enabled for your key |
| `abby_json_mode_unsupported` | Keep ABBY_JSON_MODE_FALLBACK=true or set ABBY_JSON_MODE=false |
| 429 rate limit | Lower ABBY_MAX_CONCURRENCY |
| TLS/certificate error | Connect to VPN; set ABBY_CA_BUNDLE to the approved corporate CA bundle |
| Truncated responses | Raise ABBY_MAX_OUTPUT_TOKENS |
| `abby_network_error` | Check VPN/proxy access to api.abby.abb.com |

## 16. Security

No hardcoded secrets; the key is masked in logs, exceptions and exports; TLS verification is on;
input size and pixel limits; safe output names (path traversal and Windows reserved names);
model output is treated as untrusted data and never executed; image text is declared as data in
the system prompt; no fallback to other providers; nothing is uploaded except the image being
inspected and, with `--verify`, crops of that image.

## 17. Project structure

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

## Phase 2: Inspection Setup

Phase 2 adds a Django Inspection Setup interface and SQLite registry on top of this engine. The
web layer calls the existing `InspectionEngine`; it does not construct ABBY requests.

### Start on Windows PowerShell

The current `.env` is read as-is. Do not copy `.env.example` over it. Install runtime and developer
dependencies, apply migrations, then start the local server:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). If the existing virtual environment is
missing or points to an uninstalled Python, install Python 3.11 or 3.12 and recreate it with
`py -3.11 -m venv .venv` before running the commands above. Do not remove an existing environment
until its contents are no longer needed.

Camera access requires a supported browser and normally a secure context such as localhost or
HTTPS. Image upload remains available when camera permission or hardware is unavailable.

### Data and maintenance

- SQLite: `data/panelsight.sqlite3`.
- Session-scoped temporary drafts: `data/drafts/`.
- Submitted references: `Inspection History/<safe project name>/<safe device class>/Images/` and
  `Metadata/`. The canonical crop is lossless PNG; the full source and annotated image are retained.
- Remove unsubmitted drafts older than the retention period with
  `manage.py cleanup_drafts --days 30`. Submitted reference files are not affected.

The application defaults to localhost and requires a provisioned account. Use the
production settings, TLS, a unique secret and protected backups before network deployment.

### Phase 2 verification

Offline tests run with `python -m pytest -q`; they do not call ABBY. Live ABBY checks remain opt-in.
Physical camera behavior should be verified manually on the target browser and device.

## Phase 3: Image Preparation and Inspect

The `/inspect/` workflow lists active projects and only integrity-checked submitted Golden
References. It stores a session-owned inspection draft, calls the common perception service only
after the associate selects **Inspect**, and permits text edits to device and ferrule labels. A
submitted inspection preserves both original AI output and reviewed output, the exact reference
version and digests, source and canonical crop hashes, correction audit, associate, and attempt
number. `NEEDS_REVIEW` results can be submitted; a total processing `ERROR` must be reanalysed.
Submission sets `PENDING_COMPARISON`. This phase does not compare the result with the reference or
produce a manufacturing PASS/FAIL result.

Permanent inspection evidence is placed under the same project and Golden Reference class folder
used by Inspection Setup: `Images/` contains the original source, canonical cropped PNG, and
annotation; `Metadata/` contains `panelsight.inspection.v1` JSON. Attempts are allocated in SQLite
per exact Golden Reference and Panel ID. Unsubmitted inspection drafts are included in
`manage.py cleanup_drafts --days 30`; submitted inspection evidence is retained.

After updating, apply the additive database migrations with `python manage.py migrate`. Continue
to use the Windows startup instructions above. Validate live ABBY and physical camera behavior on
the target browser and authorized images before operational use.

## Phase 4: Comparison Engine

Submitting an inspection now compares its saved evidence with the exact Golden Reference bound to that attempt. Comparison runs locally after the submission commits and consumes no additional ABBY requests. The processing and comparison statuses are independent. Comparison results and their revisions are stored separately from the immutable inspection evidence.

The Phase 3 description above describes the original submission behavior. Existing pending inspections remain available for explicit processing. Archived projects can be compared historically, while new inspections remain subject to the existing eligibility rules.

### Windows PowerShell

~~~powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py compare_inspections --pending
.\.venv\Scripts\python.exe manage.py compare_inspections --pending --include-errors
.\.venv\Scripts\python.exe manage.py compare_inspections --inspection <inspection-uuid>
.\.venv\Scripts\python.exe manage.py compare_inspections --inspection <inspection-uuid> --new-revision
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
~~~

Open http://127.0.0.1:8000/. The inspection UUID option can be repeated. Use --limit to bound batch processing. Comparison reports are saved in the existing device class folder under Comparisons/<inspection_id>/.

Set PANELSIGHT_COMPARISON_CONFIG to a JSON configuration file path to override the validated defaults. Thresholds are provisional. Missing detections require review because the available perception evidence cannot establish physical absence. Live ABBY and physical camera behavior require separate authorized validation.

See [Docs/Docs4.md](Docs/Docs4.md) for the algorithm, storage, configuration and Phase 5 interface. See [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md) for integration verification.

## Phase 5: Inspection Result and Review

Open **Inspection Result and Review** or visit [the results page](http://127.0.0.1:8000/results/). Filter by project, exact Golden Reference, panel ID, status, and attempt view. The default view shows the latest physical attempt per panel and reference. Failures appear first, followed by review, processing attention, and passed device inspections.

Each report opens the exact submitted crops and persisted comparison revision. Select a finding to highlight its available locations, switch image overlays, zoom, pan, or enlarge the evidence. Earlier attempts and revisions remain accessible. Comparison retries require an explicit action and use stored evidence without an ABBY request.

Start locally with PowerShell.

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py create_user
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

This describes the earlier inspection review milestone. See [Docs/Docs5.md](Docs/Docs5.md) for its historical integrity checks and routes. The final Phase 5 integration adds migration 0012 and authenticated wiring approval.

## Phase 6 — Inspection History

Open [Inspection History](http://127.0.0.1:8000/history/) to browse registered evidence for active and archived projects. Select a project and device name, then open Images, Metadata, or Comparisons. Each file can be viewed or downloaded individually after integrity validation. All physical attempts and comparison revisions remain accessible.

```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Phase 6 introduced read-only history without additional dependencies or AI requests. See [Docs/Docs6.md](Docs/Docs6.md) for the historical implementation. Phase 1.1 now enforces application-wide roles locally and in production.

## Phase 7 · Validation and production preparation

Phase 7 added evidence auditing, backup and recovery, offline validation and performance measurements. Its project roles have been superseded by Phase 1.1 application roles. The release classification is **PRODUCTION ACCEPTANCE PENDING**. Industrial validation and ABB approvals remain outstanding.

See [Phase 7](Docs/Docs7.md), the [deployment guide](Docs/DEPLOYMENT_GUIDE.md), and the [release checklist](reports/release_checklist.md). The local development server remains suitable for loopback use. Production requires the new migration and approved configuration.

## Final Phase 5 wiring integration

Signed Golden References use deterministic hierarchical v2 comparison. Historical references retain their original comparison path. Automatic absence verification is disabled by default.

See the [integration report](Docs/PHASE_05_INTEGRATION_REPORT.md), [pilot guide](Docs/PHASE_05_PILOT_GUIDE.md), and [production readiness checklist](Docs/PHASE_05_PRODUCTION_READINESS.md). Production qualification requires independently verified real-image results and quality-owner approval.
