# Phase 4 integration guide (for Codex)

Repository: `vipulahire1357-png/ABB_PanelSight`, branch `Optimization`, baseline
`f8e7ea1813fa931770ac6c10a15717c74cc2f88b`. Phase 4 is an isolated package. Nothing in this
delivery modifies existing files. Steps 3–6 describe the application changes Codex should make.

## 1. Source-file placement

Copy the contents of `repository/` to the repository root, preserving paths:

| Delivered path | Purpose |
| --- | --- |
| `hierarchical_comparison/__init__.py` | Public API |
| `hierarchical_comparison/__main__.py`, `cli.py` | Offline CLI |
| `hierarchical_comparison/config.py` | Versioned thresholds (`panelsight.hierarchical_comparison.config.1`) |
| `hierarchical_comparison/exceptions.py` | `EvidenceError`, `ConfigurationError` |
| `hierarchical_comparison/evidence.py` | Module A: evidence loading, integrity and binding |
| `hierarchical_comparison/attestations.py` | `panelsight.absence_attestation.v1` |
| `hierarchical_comparison/alignment.py` | Module D (global): similarity estimation |
| `hierarchical_comparison/assignment.py` | Hungarian assignment (no SciPy) |
| `hierarchical_comparison/correspondence.py` | Module B: device correspondence |
| `hierarchical_comparison/comparison.py` | Modules C, D (device-relative), E, F, G, H |
| `hierarchical_comparison/findings.py` | Deterministic finding registry |
| `hierarchical_comparison/schemas.py` | `panelsight.hierarchical_comparison.v1` result contract |
| `hierarchical_comparison/text.py` | OCR normalization (used after spatial correspondence only) |
| `hierarchical_comparison/routing.py` | `is_hierarchical_evidence` |
| `hierarchical_comparison/visualization.py` | Deterministic OpenCV annotation |
| `hierarchical_comparison/synthetic.py`, `examples.py` | Offline builders and usage example |
| `hierarchical_comparison/README.md` | Package documentation |
| `tests/hierarchical_comparison/*` | Offline tests (54) |
| `Docs/hierarchical_comparison_config.example.json` | Default configuration |

If `pyproject.toml` enumerates packages explicitly (for example `[tool.setuptools] packages = [...]`)
add `hierarchical_comparison`. No new dependency is required (pydantic, numpy, Pillow and
opencv-python-headless are already runtime requirements).

## 2. Existing interfaces consumed (unchanged)

| Module | Interface |
| --- | --- |
| `inspection_engine.v2_schemas` | `PerceptionV2`, `IssueCode` |
| `inspection_engine.v2_review` | `validate_reviewed(original, reviewed, corrections)` |
| `inspection_engine.v2_labels` | `label_assessment(device, partial=...)` |
| `inspection_engine.coordinates` | `AI_BOX_FORMAT`, `PIXEL_BOX_FORMAT`, `pixels_to_ai`, `iou` |
| `inspection_engine.schemas` | `ImageInfo`, `ProviderInfo`, `ProcessingStatus` (synthetic builders) |
| `spatial_engine.engine` | `coerce_perception`, `require_spatial_integrity`, `source_ref` |
| `spatial_engine.schemas` | `SpatialEvidence`, `ACCEPTED_STATUSES`, `Reason`, `sha256_json` |
| `spatial_engine.slot_schemas` | `TerminalSlotModel` |
| `spatial_engine.slot_localization` | `check_reference`, `localize_ferrule` |
| `spatial_engine.geometry` | `DeviceFrame`, `center` |
| `spatial_engine.config` | `SpatialConfig`, `load_spatial_config` |
| `spatial_engine` | `analyze_spatial`, `generate_terminal_slot_model` (tests and builders) |
| `adaptive_verification.schemas` | `VerificationEvidence` (optional input; imported lazily) |

`comparison_engine` is not imported. `localize_inspection` is not used because it raises for
non-eligible frames; Phase 4 calls `localize_ferrule` per ferrule with its own device mapping.

## 3. Comparison routing

Baseline behaviour: `comparison_engine/input_validation.py::load_evidence` raises
`EvidenceError("UNSUPPORTED_SCHEMA", "Hierarchical comparison is unsupported. ...", label_findings=...)`
whenever the reference metadata is `panelsight.golden_reference.v2`, the inspection metadata is
`panelsight.inspection.v2`, or either embedded perception is `panelsight.perception.v2`.

Required change (replaces the restriction at the application level, keeps the legacy guard):

1. Locate every call site of the legacy comparison entry point. Search `from comparison_engine import`
   and `comparison_engine.` in `webapp/` (inspection and history views or services), `validation/`
   and `comparison_engine/cli.py`.
2. Before the legacy call, add:

```python
from hierarchical_comparison import compare_hierarchical, is_hierarchical_evidence

if is_hierarchical_evidence(golden_reference_metadata, inspection_metadata):
    result = compare_hierarchical(
        golden_reference_metadata_bytes,            # exact stored bytes (digest verification)
        inspection_metadata_bytes,
        reference_canonical_image_bytes_or_path,
        inspection_canonical_image_bytes_or_path,
        reference_spatial=reference_spatial_json,
        inspection_spatial=inspection_spatial_json,
        slot_model=terminal_slot_model_json,
        reference_verification=reference_verification_json_or_None,
        inspection_verification=inspection_verification_json_or_None,
        absence_attestations=attestations_for_this_inspection,
        spatial_config=spatial_config_used_for_all_spatial_evidence,
    )
    # persist and present result (section 6); do not call the legacy engine
else:
    ...  # existing single-device comparison, unchanged
```

3. Leave the `UNSUPPORTED_SCHEMA` branch in `load_evidence` unchanged. It is defence in depth: the
   legacy engine must never compare hierarchical evidence, and the existing tests in
   `tests/comparison/test_input_validation.py` keep their meaning. Optionally reword its message to
   "Use hierarchical_comparison for panelsight.*.v2 evidence."
4. If a hierarchical inspection lacks any required evidence (section 5), call `compare_hierarchical`
   anyway with what is available: it returns ERROR `MISSING_EVIDENCE`, never PASS.

## 4. Schema compatibility strategy

- `panelsight.comparison.v1` (legacy) is untouched. Phase 4 writes `panelsight.hierarchical_comparison.v1`.
- Consumers must switch on `schema_version`. Verdict names are identical (`PASS`, `FAIL`, `REVIEW`, `ERROR`).
- The result validator enforces: status consistent with findings and device verdicts, summary equal to
  the detailed records, unique finding IDs, and no dangling finding references.
- Algorithm (`panelsight.hierarchical_comparison.algorithm.1.0.0`), configuration version and digest,
  and all evidence digests are recorded. A change to any of them must create a new comparison record,
  never overwrite an earlier one.

## 5. Golden Reference and Inspection evidence requirements

Golden Reference (per version, immutable once approved):

- `panelsight.golden_reference.v2` metadata with `golden_reference_id`, integer `version`,
  `project.id`, `device_class.name`, `image_hashes.canonical_sha256`, `perception`,
  `original_perception`, `corrections` (audit replayable by `validate_reviewed`).
- The exact canonical image bytes.
- Reference spatial evidence (`analyze_spatial` on the original or reviewed reference perception).
- Terminal slot model (`generate_terminal_slot_model(..., reference_id=<golden_reference_id>,
  reference_version=str(<version>), admin_definitions=..., verified_geometry=...)`). Administrator
  definitions with `capacity` and `expected_ferrule_count` are needed for confirmed wrong-position,
  swap, missing and extra-ferrule defects. Provisional slots yield REVIEW by default.
- The Phase 2 `SpatialConfig` used. Reference, inspection and slot model must share its digest.

Inspection:

- `panelsight.inspection.v2` metadata with `inspection_id`, `golden_reference.{id, version,
  metadata_sha256, image_sha256}`, `project.id`, `device_class.name`, `image_hashes.canonical_sha256`,
  `perception`, `original_perception`, `corrections`, optional `processing_status`.
- Recommended new optional binding: `golden_reference.slot_model_sha256`. When present Phase 4 verifies it.
- Exact canonical image bytes, inspection spatial evidence with the same spatial configuration,
  optional Phase 3 `VerificationEvidence` bound to that spatial evidence.
- For rotated crops supply device orientations to Phase 2 (`analyze_spatial(..., orientations=...)` or
  the OpenCV orientation option). Otherwise ferrule placement is reported as uncertain.

Absence attestations (new, administrator-only):

- Created with `create_absence_attestation(kind=..., target_id=<slot ID or reference device key>,
  inspection_id, inspection_image_sha256, inspection_perception_sha256=<inspection spatial
  source.perception_sha256>, reference_id, reference_version, reference_model_sha256, region_px,
  verified_by, verified_at)`. Kinds: `ferrule_slot`, `device`, `device_label`.
- The region should cover the projected box shown by Phase 4 (`projected_expected_box_px`), at least
  60 % by default.
- Store them as immutable records linked to the inspection; enforce administrator authorization in the
  application. The digest detects modification but does not authenticate the author.

## 6. Result presentation and persistence

- Persist `result.to_json()` as a new immutable artifact per comparison (for example next to the
  inspection run output), plus the annotated PNG from `render_comparison(result, inspection_image)`.
  No database migration is required for file storage. If a database field is preferred, Codex must
  add it in a separate migration task; Phase 4 does not change models.
- Presentation: overall verdict and `status_reason`; a device table (`devices`: key, expected and
  observed type, correspondence, label status, verdict); per device upper and lower slot tables
  (expected and observed OCR, slot verification status, slot status); defects first, then review
  findings with `reason_code`; unmatched devices and observations.
- Colours: red confirmed defect, amber review, green matched. Solid outlines are observed objects;
  dashed outlines are projected expected positions and must be labelled as such.
- Never show PASS for ERROR or REVIEW, and never hide review findings when the verdict is FAIL.
- Keep the preview (`PANELSIGHT_ADVANCED_PREVIEW`) separation: do not publish preview results to
  inspection history or Golden References.

## 7. Test commands

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m pytest -q tests/hierarchical_comparison
.\.venv\Scripts\python.exe -m pytest -q tests/comparison tests/test_spatial_integration.py tests/test_terminal_slots.py tests/test_adaptive_verification.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m hierarchical_comparison.examples --out (Join-Path output ("phase4-" + [guid]::NewGuid()))
```

The second command confirms that legacy and Phase 2/3 behaviour is unchanged. Run the full suite after
the routing change.

## 8. Rollback

1. Remove the routing branch added in section 3 (legacy calls return to the baseline path, where
   hierarchical evidence again yields `UNSUPPORTED_SCHEMA`).
2. Delete `hierarchical_comparison/`, `tests/hierarchical_comparison/` and
   `Docs/hierarchical_comparison_config.example.json`; revert any `pyproject.toml` package entry.
3. Stored `panelsight.hierarchical_comparison.v1` artifacts and attestations can remain as inert
   history; no database, Golden Reference or inspection record is modified by Phase 4.
