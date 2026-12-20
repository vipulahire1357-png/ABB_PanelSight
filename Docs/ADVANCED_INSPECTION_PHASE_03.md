# Adaptive visual verification

Phase 3 adds optional targeted verification after `AdvancedInspectionEngine`
and the offline spatial engine. One valid crop uses the existing primary
completion. Additional completions are planned only when verification is enabled,
usable regions exist, and budgets permit them. Existing v1, v2 and Django entry
points retain their behavior.

## Python

```python
from adaptive_verification import AdaptiveConfig, AdaptiveInspectionEngine
from inspection_engine import AdvancedInspectionOptions

engine = AdaptiveInspectionEngine(config=AdaptiveConfig(enabled=True))
result = engine.inspect_sync("crop.png", AdvancedInspectionOptions(annotate=False))
primary = result.primary.perception
spatial = result.spatial
verification = result.verification
```

This example uses the configured ABBY gateway. For a connection pool shared
across crops, use `async with AdaptiveInspectionEngine(...) as engine` and
`await engine.inspect(...)`. An injected client must implement the existing
`complete` interface and honor `max_attempts` for verification. The Phase 1
transport implements that limit. A primary error leaves spatial and verification
results unavailable.

For saved evidence, `build_plan(perception, spatial, image, config)` operates
offline. `await verify_existing(perception, spatial, image, config, client=client)`
executes the plan with an open client when calls are needed. `execute_plan`
can execute a previously generated plan after checking its integrity and image
identity. Paths and encoded bytes must match the original source-byte hash.
RGB arrays must match the Phase 1 array hash. Use the original image, including
its original EXIF orientation when present.

## Command line

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m adaptive_verification plan perception.json spatial.json crop.png --enable --out plan.json
& $python -m adaptive_verification verify perception.json spatial.json crop.png --enable --allow-live --out verification.json
& $python -m adaptive_verification diagnostics verification.json
& $python -m adaptive_verification evaluate truth.json perception.json spatial.json verification.json
```

Planning, reconciliation, diagnostics and evaluation are offline. The verify
command sends selected image regions to ABBY only with `--allow-live` when a
plan contains calls. Without `--enable` or an enabled configuration, verification
is disabled. Output paths must be new. Use `--config` with the
[example configuration](adaptive_config.example.json) to change limits.

An offline response file can be interpreted with
`reconcile plan.json perception.json spatial.json findings.json --out decisions.json`.
The response format is an object containing a `findings` array. Each finding
identifies an `obs_id` and `roi_id`. Boxes use half-open pixel edges within
that ROI. Nullable fields and supported values are defined in
`adaptive_verification.schemas.Finding`.

## Planning and images

The planner considers device identities, label visibility, device boundaries,
ferrule text, duplicate or missing geometry, and Phase 2 association statuses.
Clean observations are omitted. A deterministic priority combines decision
importance, association severity, image detail and region cost. Scores are
ordering heuristics. Each candidate records its reasons, search area, estimated
resources, decision and any skip reason.

ROIs come from the orientation-corrected original. Label crops use padding;
missing labels search the device body. Association crops include the ferrule
and candidate bodies. A missing ferrule can use a validated row only when
the target is uniquely identifiable there. Unsafe regions remain unresolved.
Nearby targets can share a crop with separate coordinates. Images are encoded
as lossless PNG. Vertical labels can be rotated automatically, and supplied
orientation hints can request a correction for an observation. The recorded
transform maps ROI pixel edges back to the source. Resizing and optional
upscaling change presentation and cannot recover absent source detail.
Overlapping ferrule detections can be checked together using their recorded
observation IDs and boxes.

Quality measurements use bounded grayscale samples and provisional blur and
exposure thresholds. Regions failing these checks are skipped for review.
The source-pixel, output dimensions, PNG size, batch size, target, completion,
HTTP attempt, output-token and time limits apply per crop. HTTP attempts include
transport retries and JSON-mode fallback. Requested output-token limits cover
logical completions. Actual billed usage depends on the gateway.

## Evidence and review

`panelsight.adaptive_plan.v1` binds its targets, ROI transforms, image hashes,
budgets and source identity. `panelsight.adaptive_verification.v1` contains the
plan, findings, per-task decisions, call statistics and stage timings. Both
have integrity digests. The records retain the original perception and spatial
identities. Digests detect changes and do not authenticate an untrusted author.

Reconciliation retains conflicting text, invalid boxes, missing findings and
failed calls for review. An empty label area requires explicit visible-area
evidence. Occlusion remains uncertain. Duplicate identity labels remain
reviewable. Duplicate ferrule checks preserve both original observations for
review. Physical association requires a visible connection and a
geometry-gated candidate. Association and device-structure proposals remain
reviewable. OCR prefixes never determine ownership. Upstream review reasons
remain visible alongside task decisions.

Reference slots are optional. Supply a verified reference identity and explicit
reference-to-inspection device mapping. The model and spatial configuration
must pass Phase 2 integrity and compatibility checks. Provisional slots do not
trigger calls. Slot-only uncertainty remains for review. No slot absence or
inspection defect is inferred.

## Evaluation

Evaluation requires independently verified, observation-matched truth. For example

```json
{
  "image_sha256": "<64 lowercase hexadecimal characters>",
  "verified": true,
  "targets": [
    {"obs_id": "D01-ID", "text": "X1", "label_visibility": "readable"},
    {"obs_id": "D01-U01", "box_px": [120, 230, 180, 290],
     "parent_device_obs_id": "D01", "row": "upper"}
  ]
}
```

Metrics report coverage, correctness and false corrections for the primary
evidence, accepted task results and reviewed proposals separately. The evaluation
assumes observation IDs were matched by a reviewer. It does not measure
undetected devices or end-to-end recall. Token sums include reporting coverage
and remain null when unavailable. Representative, independently verified images
are needed to calibrate quality thresholds and measure live accuracy.
