# Advanced Inspection Phase 2

The offline `spatial_engine` consumes `panelsight.perception.v2` and produces
`panelsight.spatial.v1` evidence. Reference generation produces
`panelsight.terminal_slots.v1` models. Inspection-time localization requires an
explicit, independently verified device mapping.

The existing Django and comparison workflows retain their current contracts.
This package provides opt-in integration hooks and makes no ABBY requests.
The supplied historical implementation notes are preserved in
[ADVANCED_INSPECTION_PHASE_02_SUPPLIED_IMPLEMENTATION.md](ADVANCED_INSPECTION_PHASE_02_SUPPLIED_IMPLEMENTATION.md).

## Windows quick start

Run from the repository root. Choose a new output directory for every run.

```powershell
$run = Join-Path (Get-Location) ("output/phase2-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m spatial_engine --help
.\.venv\Scripts\python.exe -m spatial_engine analyze Docs/advanced_perception_v2_example.json --out (Join-Path $run "spatial.json")
.\.venv\Scripts\python.exe -m spatial_engine slots Docs/advanced_perception_v2_example.json (Join-Path $run "spatial.json") --reference-id TEST-REF --reference-version 1 --out (Join-Path $run "slots.json")
.\.venv\Scripts\python.exe -m spatial_engine analyze tests/fixtures/spatial/perception_three_terminal_groups.json --out (Join-Path $run "synthetic.json")
.\.venv\Scripts\python.exe -m spatial_engine evaluate tests/fixtures/spatial/truth_three_terminal_groups.json (Join-Path $run "synthetic.json")
.\.venv\Scripts\python.exe -m spatial_engine analyze Docs/advanced_perception_v2_example.json --image tests/fixtures/synthetic_device.png --annotate (Join-Path $run "overlay.png") --out (Join-Path $run "annotated.json")
```

Outputs are published as new files. The image must match the source hash and
orientation-corrected dimensions recorded by Phase 1. PNG and JPEG overlays
show geometric evidence and its uncertainty. They make no manufacturing decision.
The Phase 1 example is synthetic and its boxes are illustrative.

## Python integration

```python
from spatial_engine import (
    analyze_spatial, save_spatial_evidence, load_spatial_evidence,
    generate_terminal_slot_model, localize_inspection,
)

# A PerceptionV2 object can come directly from AdvancedInspectionResult.perception.
reference_spatial = analyze_spatial(reference_perception)
model = generate_terminal_slot_model(
    reference_perception, reference_spatial,
    reference_id="approved-reference-id", reference_version="1",
    admin_definitions=reviewed_row_definitions,
)

inspection_spatial = analyze_spatial(inspection_perception)
result = localize_inspection(
    model, inspection_spatial, independently_verified_device_mapping,
    expected_reference=model.reference,
)
```

The mapping keys are reference device keys and the values are device observation
IDs in the current inspection. The caller must establish the physical mapping.
Equal observation IDs across crops provide no identity evidence. The full
`ReferenceIdentity` binds the reference ID, version, perception digest,
spatial digest and image digest. Supply the independently stored identity as
`expected_reference` when retrieving a model from storage.

Use `save_spatial_evidence` and `load_spatial_evidence` for spatial records and
`load_terminal_slot_model` for slot models. Loading and consuming evidence
checks its structure and digest. `project_slots` projects a validated reference
device into a supplied target frame. `check_reference` checks model integrity
and the expected identity. `localize_ferrule` is a lower-level operation requiring
an accepted association, matching device observation ID and matching geometry.

## Association and slot evidence

Device-relative coordinates use the device box width and height. Values outside
0–1 are valid for labels above or below a body. Optional rotation is approximate
and requires a bound image or an explicit supplied angle. Perspective is unmodelled.
Candidate gates, weighted geometric costs and competing-device and row margins
determine association. OCR text is retained for traceability and never selects a
device. Scores are costs and have no calibrated probability interpretation.

Statuses include `provider_supported`, `geometry_supported`, `conflicting`,
`ambiguous`, `unassigned`, `invalid_geometry` and `insufficient_evidence`.
Unresolved observations retain their candidates and require review.
`connectivity_proven` remains false.

Slot generation prefers administrator-confirmed definitions, then reviewed
physical geometry, then provisional ferrule clusters. Upper and lower rows are
independent. Definitions use device-relative intervals, or pixel intervals for
reviewed geometry. Reviewer and date are retained in the row provenance.
Provisional slots have `physical_terminal=false`. No OCR suffix, interpolation,
or fixed device count creates a verified terminal. Missing observations remain
unconfirmed and no defect or PASS/FAIL decision is made.

## Configuration and integrity

Use `--config Docs/spatial_config.example.json` for analysis and slot generation.
Pass the same configuration to localization. Defaults and profiles are provisional
engineering thresholds requiring representative validation. The configuration hash
is deterministic. Invalid settings are rejected.

The spatial content digest excludes runtime metrics and digest fields so repeated
analysis has stable reference identity. The record digest also covers runtime
metrics. The slot model digest covers its complete content except the digest
itself. These hashes detect corruption and mismatches. Authenticity requires
trusted storage and independently protected reference identities.

## Validation

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m pytest -q tests/test_spatial_geometry.py tests/test_spatial_association.py tests/test_terminal_slots.py tests/test_spatial_integration.py tests/test_spatial_hardening.py
.\.venv\Scripts\python.exe -m tests.benchmark_spatial --runs 5
```

Input limits include 128 devices, 1,024 ferrules, 100,000 candidate evaluations
and 64 slot positions per row. Images are bounded to 80 million pixels and
60 MiB for encoded input. Output publication requires filesystem hard-link
support. See the [integration report](../ADVANCED_INSPECTION_PHASE_02_INTEGRATION_REPORT.md)
for the audit, test results and remaining validation work.
