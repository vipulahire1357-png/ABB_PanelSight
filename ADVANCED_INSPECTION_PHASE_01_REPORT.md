# Advanced Inspection Phase 1

## Baseline and scope

Development started on commit `92f01a41803488f3a66b63742120f7a593b83f16`. The
working tree was clean on `main`, tracking `origin/main`. The requested
`Optimization` branch was created locally. No commits or pushes were made.

The existing v1 engine handles one target device and is used by the Django
perception service, Golden Reference and inspection records, and comparison
validation. Those contracts and workflows remain unchanged. The new engine is
opt-in through its Python interface or standalone CLI.

## Architecture

1. Load and validate the crop, apply orientation correction, assess image quality,
   and prepare the image with the existing image processing code.
2. Send one hierarchical prompt and one image to the existing ABBY client.
3. Parse the response, retain redacted raw evidence, and validate individual
   observations without discarding the other usable observations.
4. Convert normalized boxes to original-image pixels, sort spatially, and assign
   deterministic observation IDs.
5. Assess visibility, label evidence, boundaries, duplicates, row consistency,
   and spatial plausibility. Preserve uncertain observations for review.
6. Draw an optional OpenCV overlay on a copy and return perception v2 metadata.

The model supplies preliminary physical associations. OCR text never determines
association or ordering. A spatially implausible association is marked uncertain,
with the provider's proposed parent retained as `candidate_parent_device_id`.
The engine does not search for a replacement parent.

## Contract

The canonical Pydantic result is `panelsight.perception.v2` in
`inspection_engine/v2_schemas.py`. V1 remains `panelsight.perception.v1`.

| Field | Meaning |
| --- | --- |
| `image`, `coordinates` | Source hash, orientation, dimensions, transforms, and coordinate conventions |
| `status` | `COMPLETE`, `NEEDS_REVIEW`, or `ERROR` for extraction processing |
| `profile`, `visibility_threshold` | Operator guidance and the threshold used |
| `device_count`, `devices` | Detected logical devices, each with body, label, visibility, grouping evidence, rows and ferrules |
| `partial_devices` | Excluded low-visibility or malformed device observations retained for review |
| `unassigned` | Observations with no supported parent |
| `issues` | Structured codes, severity, source path and observation ID where available |
| `raw_provider_evidence` | Redacted response text and parsing/truncation indicators |
| `provider`, `metrics`, `image_quality` | Provider configuration, usage, latency and provisional image quality information |

Provider boxes use normalized `[ymin, xmin, ymax, xmax]` on a 0–1000 scale.
Canonical boxes use half-open `[xmin, ymin, xmax, ymax]` pixel coordinates
relative to the orientation-corrected original crop. Invalid boxes are retained
as raw evidence where possible and have no canonical coordinates.

Each device carries `device_type`, `registered_device_name`, `visibility`,
`boundary`, `boundary_evidence`, a `device` box, a `device_id` observation,
`upper`, `lower`, `unassigned`, and `rows`. Each observation carries its
kind, row, text, OCR status, candidates, box evidence, association, provenance
and review issues. A supported parent is stored in `parent_device_id`.
An uncertain proposed parent is stored in `candidate_parent_device_id`.
Row visibility distinguishes `present`, `empty`, `not_visible`, `partial`
and `uncertain`.

Device IDs such as `D01` and label IDs such as `D01-ID` are generated from
spatial order. Upper and lower ferrules are ordered independently within each
device. Global unassigned observations use `X01` and subsequent IDs. These IDs
are local to each result and carry no electrical terminal meaning.

Visibility is a model estimate, with `calibrated=false`. The default threshold
is 0.75 and can be set with `DEVICE_VISIBILITY_THRESHOLD` or per invocation.
A device with no visible label and an estimated fraction at or below the
threshold is retained in `partial_devices`. A visible label or readable ID can
support retaining a partially visible device. Uncertain visibility requires
review. Label absence requires a visible expected area and explicit evidence
of absence.

The full [synthetic example](Docs/advanced_perception_v2_example.json) was produced
with a mocked response. The following is an excerpt.

```json
{
  "schema_version": "panelsight.perception.v2",
  "status": "COMPLETE",
  "device_count": 1,
  "devices": [
    {
      "obs_id": "D01",
      "device_type": "terminal_block",
      "device_id": {"obs_id": "D01-ID", "text": "X1"},
      "upper": [{"obs_id": "D01-U01", "text": "-X1-1", "parent_device_id": "D01"}]
    }
  ]
}
```

## Prompt and API behavior

The centrally maintained prompt is `hierarchical.v1` in
`inspection_engine/prompts.py`. Its matching schema is returned by
`hierarchical_json_schema()`. The existing client uses JSON-object mode by
default. Optional strict JSON schema support remains controlled by the existing
configuration and is unverified for the gateway.

The engine calls `AbbyClient.complete` once per valid crop. It makes no
targeted verification calls. Existing transport retries and JSON-mode fallback
can increase the number of HTTP attempts. Metrics record actual attempts and
provider-reported tokens. Invalid images make no inference request.

## Files

| File | Change |
| --- | --- |
| `inspection_engine/v2_schemas.py` | Created the canonical hierarchical contract |
| `inspection_engine/v2_processing.py` | Created response normalization, spatial ordering and issue collection |
| `inspection_engine/v2_devices.py` | Added logical device grouping and visibility assessment |
| `inspection_engine/v2_labels.py` | Added device label evidence and assessment |
| `inspection_engine/v2_ferrules.py` | Added preliminary ferrule and row validation |
| `inspection_engine/v2_engine.py` | Created the opt-in single-request engine |
| `inspection_engine/v2_evaluation.py` | Created verified-ground-truth evaluation |
| `inspection_engine/v2_cli.py` | Created standalone inspection, crop, annotation and evaluation commands |
| `inspection_engine/prompts.py` | Added the versioned prompt and provider schema |
| `inspection_engine/annotation.py` | Added hierarchical overlays |
| `inspection_engine/config.py` | Added the visibility threshold setting |
| `inspection_engine/__init__.py` | Exported the v2 interface |
| `tests/test_advanced_perception.py`, `tests/test_advanced_evaluation.py` | Added offline tests |
| `Docs/advanced_perception_v2_example.json` | Added mocked example metadata |
| `README.md`, this report | Added discovery and implementation documentation |

## Testing

Run the offline suite from the repository root.

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
$testDir = Join-Path (Get-Location) (".pytest-tmp-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m pytest -q --tb=short --basetemp $testDir
```

The first baseline run encountered a Windows permission error in the default
pytest temporary directory. Using a fresh workspace temporary directory resolved
it. Offline tests use mocked ABBY responses and do not measure real-image accuracy.
The final full regression run passed **388 tests**, with **3 skipped** and
**8 subtests passed**. The new advanced tests passed **31 tests**.
Live ABBY tests were not run.

## Preparing the supplied images

The following commands create new PNG crops locally. Coordinates are
orientation-corrected, half-open pixel boxes. Review each crop before any
authorized upload. These boxes target the terminal groups, integrated MCB and
fuse holders in the supplied sample images.

```powershell
$python = ".\.venv\Scripts\python.exe"
$cropDir = Join-Path "output" ("phase1-crops-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $cropDir | Out-Null
& $python -m inspection_engine.v2_cli crop --image assets/n-tbF2.jpg --box 145 1300 1950 2730 --output "$cropDir/terminal.png"
& $python -m inspection_engine.v2_cli crop --image assets/mcbF11.jpg --box 740 770 1365 2850 --output "$cropDir/mcb.png"
& $python -m inspection_engine.v2_cli crop --image assets/fuseF11.jpg --box 170 520 1960 3020 --output "$cropDir/fuse.png"
```

Local crops prepared during development are also in
`output/phase1-crops-e185c4e91bd041148d0dec94c8e74de4`. They contain source
inspection evidence and are excluded from Git.

### Live inspection

These commands upload the selected crops to ABBY. Run them only after obtaining
authorization for those images. No live requests were made during implementation.
The supplied expected counts are 3 terminal groups, 1 MCB and 5 fuse holders.
Those expectations do not influence inference.

```powershell
& $python -m inspection_engine.v2_cli inspect --image "$cropDir/terminal.png" --profile terminal_block --allow-live --output output/phase1-live
& $python -m inspection_engine.v2_cli inspect --image "$cropDir/mcb.png" --profile mcb --allow-live --output output/phase1-live
& $python -m inspection_engine.v2_cli inspect --image "$cropDir/fuse.png" --profile fuse --allow-live --output output/phase1-live
```

The CLI writes original evidence, an overlay, metadata and metrics to a new
run directory. Exit code 0 means complete extraction, 2 means review is needed,
and 1 indicates an error. These are processing statuses.

### Offline evaluation

```powershell
& $python -m inspection_engine.v2_cli evaluate --predictions output/phase1-live
& $python -m inspection_engine.v2_cli evaluate --predictions output/phase1-live --ground-truth path/to/verified-annotations --output output/phase1-evaluation.json
& $python -m inspection_engine.v2_cli annotate --image "$cropDir/mcb.png" --metadata path/to/metadata.json --output output/mcb-overlay.jpg
```

Ground truth must be manually verified for the exact crop. Each JSON file uses
the crop filename as `image`, unique local device keys, pixel boxes, exact text,
and ferrule parent keys. Set `verified` to true only after manual verification.
The following is a format example requiring annotation.

```json
{
  "image": "example.png",
  "verified": false,
  "devices": [{"key": "A", "box": [20, 30, 120, 150], "label": {"text": "X1"}}],
  "ferrules": [{"box": [40, 5, 80, 25], "text": "-X1-1", "parent": "A", "row": "upper"}]
}
```

The evaluator rejects unverified annotations. It matches boxes one-to-one by
IoU, with a default threshold of 0.5. It reports device precision, recall, count
accuracy, matched device IoU, label exact match, ferrule precision and recall,
ferrule exact match, preliminary association accuracy and row accuracy.
Readable ground-truth labels and known parent/row annotations form the
respective accuracy denominators. Unmatched observations count as incorrect.
Operational metrics include actual API attempts, primary latency, unresolved
observation rate and token totals with reporting coverage. Without verified
ground truth, accuracy is null.

## Limitations and next phase

- Physical grouping and connectivity depend on the visual model. Ambiguous
  boundaries and unclear labels require human review.
- Visibility estimates and image quality thresholds are provisional.
- Dense crops can exceed the configured output token limit. Truncated responses
  require review or produce an error when JSON cannot be parsed.
- Live accuracy, latency and industrial reliability remain unmeasured.
- The next phase can consume v2 device IDs, boxes, row states, candidate parents
  and provenance for spatial association and terminal slot modeling. V2 evidence
  must remain hierarchical. Django publication and comparison need an explicit
  migration before they can consume it.
