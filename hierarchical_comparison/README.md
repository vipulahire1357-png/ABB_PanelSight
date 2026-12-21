# hierarchical_comparison — ABB PanelSight Phase 4 and Phase 5

Deterministic, offline comparison of a hierarchical (multi-device) inspection crop against one exact
Golden Reference version. It consumes saved Phase 1 (`panelsight.perception.v2`), Phase 2
(`panelsight.spatial.v1`, `panelsight.terminal_slots.v1`) and optional Phase 3
(`panelsight.adaptive_verification.v1`) evidence and produces
`panelsight.hierarchical_comparison.v1`. It makes no ABBY or Gemini requests.

AI provides visual observations. Geometry establishes physical relationships. Golden References
establish expected configurations. Deterministic rules establish verdicts.

## Python

```python
from hierarchical_comparison import compare_hierarchical, render_comparison

result = compare_hierarchical(
    "golden_reference.json", "inspection.json",          # v2 metadata (paths, bytes or dicts)
    "reference.png", "inspection.png",                    # canonical crops (hash-verified)
    reference_spatial="reference_spatial.json",           # Phase 2 spatial evidence of the reference
    inspection_spatial="inspection_spatial.json",         # Phase 2 spatial evidence of the inspection
    slot_model="terminal_slots.json",                     # Golden Reference terminal slot model
    inspection_verification=None,                         # optional Phase 3 record
    absence_attestations=[],                              # optional administrator attestations
    spatial_config=None,                                  # the Phase 2 config used for the evidence
)
print(result.status, result.status_reason)
annotated_bgr = render_comparison(result, "inspection.png")
```

`result.to_json()` serializes the full record; `result.substantive_dict()` excludes the timestamp
and latency so repeated runs can be compared byte for byte.

## Command line

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
$python = ".\.venv\Scripts\python.exe"
& $python -m hierarchical_comparison compare --reference-metadata gr.json --inspection-metadata insp.json `
  --reference-image ref.png --inspection-image insp.png --reference-spatial ref_spatial.json `
  --inspection-spatial insp_spatial.json --slot-model slots.json --out new\result.json --annotated new\annotated.png
& $python -m hierarchical_comparison.examples --out new\example
```

Exit codes: 0 PASS, 3 REVIEW, 6 FAIL, 4 ERROR, 2 usage error. Output paths must not exist.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| PASS | Every reference device, label and terminal was reliably matched and verified; no finding exists. |
| FAIL | At least one independently confirmed defect. Review findings remain listed. |
| REVIEW | Evidence is insufficient or conflicting and no defect is confirmed. |
| ERROR | Invalid, missing, unsupported or tampered evidence, or a processing failure. |

Results are hierarchical: ferrule, terminal slot, device label, device and crop. Every finding has a
stable code, a machine-readable `reason_code`, device identities, expected and observed values,
observed boxes (inspection pixels), projected expected boxes (inspection pixels, never presented as
observations) and supporting evidence.

## Absence evidence

An unmatched slot or device is never treated as missing by itself. Confirmed `MISSING_FERRULE` and
`MISSING_DEVICE` require reliable correspondence, verified terminal geometry, a projection inside the
crop, full row and device visibility, no unresolved nearby observation and positive absence evidence.
Phase 3 has no task that confirms an empty terminal, so that evidence is an
`AbsenceAttestation` (`panelsight.absence_attestation.v1`) recorded by an administrator and bound to
the inspection image, inspection perception, Golden Reference version and slot model. Without it the
result is `SUSPECTED_MISSING_FERRULE` / `SUSPECTED_MISSING_DEVICE` (REVIEW).

A confirmed missing device label uses the existing Phase 1 rule (`label_assessment(...) == "missing"`,
visible empty label area) or a Phase 3 `visible_expected_area_empty` decision, plus verified images and
reliable device geometry. Occluded or unreadable labels stay REVIEW.

## Provisional slots

Slots derived from observed ferrules (`verification_status = provisional`) are not physical terminals.
By default (`ferrules.provisional_slot_policy = "review"`) matches on provisional slots are reported as
`MATCH_PROVISIONAL` with one `UNVERIFIED_SLOT_POSITIONS` finding per device row, so the crop cannot
PASS. With `"compare"`, provisional matches may pass, but deviations on provisional slots are still
never confirmed defects.

## Configuration

`Docs/hierarchical_comparison_config.example.json` lists every threshold. Values are engineering
defaults normalized by device dimensions, not calibrated probabilities. Validate them on
representative, independently verified crops before production use. The configuration digest is
recorded in every result.


## Phase 5: approved wiring signature and positive-match comparison

When a reference version carries an approved `panelsight.wiring_signature.v1`, the engine
produces `panelsight.hierarchical_comparison.v2`. Without a signature, the Phase 4 behaviour
above is unchanged.

```python
from hierarchical_comparison import build_wiring_signature, compare_hierarchical

signature = build_wiring_signature(
    reviewed_perception=ref_meta["perception"], original_perception=ref_meta["original_perception"],
    corrections=ref_meta["corrections"], spatial=reference_spatial, slot_model=slot_model,
    reference_id=ref_meta["golden_reference_id"], reference_version=ref_meta["version"],
    approval={"approved_by": "admin", "approved_at": "2026-01-01T00:00:00Z",
              "rows": [{"device_obs_id": "D01", "row": "upper", "completeness": "complete"},
                       {"device_obs_id": "D01", "row": "lower", "completeness": "empty"}]})
result = compare_hierarchical(..., wiring_signature=signature, absence_verification=None)
for device in result.wiring:
    print(device.reference_device_key, device.upper.status, device.upper.expected_sequence, device.upper.observed_sequence)
```

A row is MATCH when coverage is sufficient, the counts are equal, the OCR sequence is exact,
every ferrule is within its `tol_u` and `tol_v`, neighbour spacing is consistent and there are
no unresolved observations. Otherwise the row is compared by geometric sequence alignment and
classified (wrong ID, swap, incorrect position, wrong row or device, extra, suspected or
confirmed missing).

Confirmed absence needs a sealed `panelsight.absence_verification.v1` decision
(`adaptive_verification.absence`) or an administrator attestation for the exact projected
region.

Thresholds: `Docs/wiring_comparison_config.example.json`
(`panelsight.wiring_comparison.config.1`). Calibration: `hierarchical_comparison.tolerance.calibrate`.

Benchmark (offline, synthetic, new output path):

```powershell
.\.venv\Scripts\python.exe -m hierarchical_comparison.benchmark synthetic --out output\phase5-bench-<new>
```
