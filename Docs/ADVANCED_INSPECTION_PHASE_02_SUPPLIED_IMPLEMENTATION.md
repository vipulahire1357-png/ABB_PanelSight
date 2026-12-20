# ABB PanelSight — Advanced Inspection Phase 2: Spatial Intelligence Engine

## 1. Baseline

| Item | Value |
| --- | --- |
| Repository | https://github.com/vipulahire1357-png/ABB_PanelSight |
| Branch | `Optimization` |
| Baseline commit | `dd77027cdda31809eca3d3565b814be3ef14c46e` ("Phase 1: Hierarchical Multi-Device Perception Engine", parent `92f01a4`) |
| Source used for analysis | The supplied Repomix context of the repository (all 226 text files). The commit and its file list were confirmed on GitHub, and `inspection_engine/v2_ferrules.py` at that commit was compared byte-for-byte with the supplied context. Binary assets (for example `tests/fixtures/synthetic_device.png`) are not part of the packed context. |
| Remote changes | None. No commits, pushes or pull requests. |

Files studied: `ADVANCED_INSPECTION_PHASE_01_REPORT.md`, `Docs/advanced_perception_v2_example.json`,
`inspection_engine/{v2_schemas,v2_engine,v2_processing,v2_devices,v2_labels,v2_ferrules,v2_evaluation,v2_cli,coordinates,prompts,annotation,schemas,evaluation}.py`,
`comparison_engine/` (notably `geometry.py`, `schemas.py`), `webapp/models.py` (`GoldenReference`),
`tests/conftest.py`, `tests/test_advanced_perception.py`, `tests/test_advanced_evaluation.py`,
`pyproject.toml`, `requirements*.txt`.

Facts taken from the implementation and relied on:

- `PerceptionV2.devices` / `partial_devices` / `unassigned`; `V2Device.device` (`BoxEvidence`), `device_id`,
  `upper`, `lower`, `unassigned`, `rows` (`V2Rows` with `present|empty|not_visible|partial|uncertain`),
  `boundary`, `boundary_evidence`, `visibility` (`DeviceVisibility`), `issues`, `needs_review`, `source_path`.
- `V2Observation.parent_device_id`, `candidate_parent_device_id`, `association`
  (`provider_observed|uncertain|unassigned`), `row`, `box_px` (half-open `[x0,y0,x1,y1]` canonical pixels),
  `provenance.source_path`, `issues` (`IssueCode`).
- `PerceptionV2.check_identity` invariants (parent/candidate consistency, global observations unparented, unique IDs).
  Validators run only at construction, so Phase 2 re-validates every input from a dump.
- Phase 1 implausibility rule (`v2_ferrules.assess_device_rows`): centre beyond 0.5 W horizontally or 1 H
  vertically. Phase 2 default gates use the same normalized limits, so Phase 2 is never more permissive.
- `GoldenReference.id` is a UUID and there is no reference version column; Phase 2 therefore takes
  `reference_id` and `reference_version` explicitly and binds them to content hashes.

## 2. Files

### Created

| Path | Purpose |
| --- | --- |
| `spatial_engine/__init__.py` | Public API |
| `spatial_engine/__main__.py`, `cli.py` | Offline CLI (`analyze`, `slots`, `evaluate`) |
| `spatial_engine/exceptions.py` | `SpatialError`, `SpatialInputError`, `SpatialConfigError`, `ReferenceMismatchError`, `IntegrityError` |
| `spatial_engine/config.py` | Versioned, validated, hashable configuration (`panelsight.spatial.config.1`) |
| `spatial_engine/schemas.py` | `panelsight.spatial.v1` contract |
| `spatial_engine/slot_schemas.py` | `panelsight.terminal_slots.v1` contract (inputs, slot model, localization) |
| `spatial_engine/geometry.py` | Device frames, features, row costs, optional OpenCV orientation estimate |
| `spatial_engine/device_regions.py` | Eligibility, uncertainty, inspection regions, boundary ambiguity zones |
| `spatial_engine/candidates.py` | Ferrule collection, vectorized prefilter, gates and costs |
| `spatial_engine/association.py` | Decision engine |
| `spatial_engine/engine.py` | `SpatialAssociationEngine`, `analyze_spatial`, serialization |
| `spatial_engine/topology.py` | Terminal block / MCB / fuse holder topology profiles |
| `spatial_engine/terminal_slots.py` | Golden Reference slot generation |
| `spatial_engine/slot_localization.py` | Slot ranking, localization, projection, reference checks |
| `spatial_engine/assessment.py` | Reference quality assessment |
| `spatial_engine/annotation.py` | Diagnostic overlays |
| `spatial_engine/evaluation.py` | Verified ground-truth format and metrics |
| `tests/spatial_helpers.py` | Fixture builders that run the real Phase 1 normalizer |
| `tests/test_spatial_geometry.py`, `test_spatial_association.py`, `test_terminal_slots.py`, `test_spatial_integration.py` | Offline tests |
| `tests/fixtures/spatial/*.json` | Synthetic PerceptionV2 fixtures, verified-format ground truth, admin definitions |
| `Docs/ADVANCED_INSPECTION_PHASE_02.md` | Integration overview |
| `Docs/spatial_evidence_v1_example.json`, `Docs/terminal_slots_v1_example.json`, `Docs/spatial_config.example.json` | Offline examples and default configuration |
| `patches/0001-pyproject-register-spatial-engine.patch` | Packaging hook |

### Existing files requiring changes

| File | Change | Purpose |
| --- | --- | --- |
| `pyproject.toml` | Add `"spatial_engine"` to `[tool.setuptools] packages` (patch supplied) | Installation as a package. Not needed for running tests from the repository root. |

No Phase 1, v1, comparison or Django file is modified. Optional (not supplied, at Codex's discretion):
a README link to `Docs/ADVANCED_INSPECTION_PHASE_02.md`.

### Reused existing utilities

`inspection_engine.coordinates.center/iou`, `inspection_engine.evaluation.match_boxes`,
`inspection_engine.annotation.draw_box/ascii_label`, the Phase 1 `process_hierarchy` normalizer (tests only)
and `tests/conftest.FakeClient`. `comparison_engine.geometry.Frame` was not reused because it is axis-aligned
only and centre-based; `DeviceFrame` adds an explicit, recorded rotation option.

## 3. Algorithms

### 3.1 Device-relative frame

For a valid device box `B = (x_min, y_min, x_max, y_max)`, `W = x_max - x_min`, `H = y_max - y_min`:

```text
u = (x - x_min) / W        v = (y - y_min) / H
```

Values outside `[0, 1]` are preserved. If a rotation `θ` is available, points are first rotated by `-θ`
about the box centre `(c_x, c_y)`:

```text
x' = c_x + (x - c_x) cos(-θ) - (y - c_y) sin(-θ)
y' = c_y + (x - c_x) sin(-θ) + (y - c_y) cos(-θ)
```

Rotation sources: `none` (default, `axis_aligned_bbox`), `supplied` (caller, |θ| ≤ 45°) or
`opencv_line_estimate` (disabled by default). The estimator runs Canny + probabilistic Hough on the device body,
keeps segments within `max_abs_angle_deg` of vertical/horizontal, and accepts the median angle only if at least
`min_lines` segments agree within `max_angle_spread_deg` (median absolute deviation). An axis-aligned box alone
never implies a rotation or a perspective correction. Each frame records its transform and limitations.

Features per (ferrule, device): `u, v` of the label-box centre, normalized box, horizontal overlap
`|[u0,u1] ∩ [0,1]| / (u1 - u0)`, horizontal displacement `h = max(0, -u, u - 1)`, signed displacement
`u - 0.5`, signed distances to upper (`v`) and lower (`v - 1`) boundaries, and row side
(`upper` if `v < s - b`, `lower` if `v > s + b`, else `ambiguous`; `s = row_split`, `b = row_ambiguity_band`).

### 3.2 Regions and boundary zones

Per device (device-relative, converted to pixels and clipped to the image): body `[0,0,1,1]`; label box
(expanded by `label_region_margin`) when evidenced; upper region `[-g_h, -R_u, 1+g_h, s+b]`; lower region
`[-g_h, s-b, 1+g_h, 1+R_l]`, with `g_h = max_horizontal_outside`, `R_u/R_l = upper/lower_reach`.
Regions of neighbours overlap on purpose, which creates competing candidates.

Two devices are adjacent when vertical body overlap ≥ `adjacency_min_vertical_overlap · min(H_a, H_b)` and
gap ≤ `adjacency_max_gap · min(W_a, W_b)`. A shared-edge zone is centred on the gap midpoint with half-width
`max(gap/2, boundary_zone_fraction · min(W_a, W_b))`; overlapping bodies create a `body_overlap` zone. The
more conservative of the two type profiles applies. No fixed pixel thresholds are used.

### 3.3 Eligibility and device uncertainty

`eligible` (valid box, in `devices`, supported type), `competitor_only` (partial device or unsupported type:
competes, can never be selected), `unusable` (no box). Device uncertainty
`g = min(1, Σ penalties)` for ambiguous boundary (boundary not `clear`, evidence `uncertain` or inconsistent
with the type, or Phase 1 `AMBIGUOUS_DEVICE_BOUNDARY`), uncertain visibility, partial visibility and unsupported type.

### 3.4 Candidates and hard gates

Every ferrule observation is processed: device `upper`, `lower`, `unassigned`, partial-device ferrules and
global unassigned ferrules. Device labels are not associated. The provider parent is
`parent_device_id` or, for Phase 1 `uncertain` observations, `candidate_parent_device_id`; it is always
evaluated, even when outside the prefilter. A NumPy prefilter selects devices whose gate-expanded x-span
contains the ferrule centre (O(D) vectorized per ferrule; only nearby devices are evaluated exactly).
Each (device, row) candidate is rejected by:

| Gate | Condition |
| --- | --- |
| `HORIZONTAL_GATE` | `h > max_horizontal_outside` |
| `VERTICAL_GATE` | upper: `v < -R_u`; lower: `v > 1 + R_l` |
| `ROW_SIDE_GATE` | upper: `v > s + b`; lower: `v < s - b` |
| `DEVICE_BOX_INVALID` / `FERRULE_BOX_INVALID` | Missing canonical box |

### 3.5 Geometric cost

```math
C = w_h\,h + w_b\,\beta + w_r\,\rho + w_o\,(1 - \text{overlap}) + w_g\,g
```

| Term | Definition (gate-passing range) |
| --- | --- |
| `h` | Centre displacement outside the device x-span, device widths, `[0, g_h]` |
| `β` | Distance from the connection edge, normalized by the admissible reach on that side: upper `-v/R_u` (v ≤ 0) or `v/s` (v > 0); lower `(v-1)/R_l` (v ≥ 1) or `(1-v)/(1-s)`; `[0, 1]` |
| `ρ` | Penetration into the row band toward the opposite side: upper `clip((v-(s-b))/(2b), 0, 1)`, lower `clip(((s+b)-v)/(2b), 0, 1)` |
| `1 - overlap` | Fraction of ferrule width outside the device x-span |
| `g` | Device uncertainty |

Defaults `w_h=1.0, w_b=0.5, w_r=0.5, w_o=0.5, w_g=0.5`. Every component is dimensionless and normalized by
device size, which makes the cost invariant to translation, uniform scale, crop size and resolution (verified by
tests). Horizontal terms dominate because adjacent devices are separated horizontally; vertical terms resolve rows.
The cost is an explainable ranking quantity, not a probability, and is reported per component.

Provider evidence is intentionally not a cost term. It is used only as corroboration: agreement allows the
relaxed limit `max_accept_cost_corroborated` (1.2) instead of `max_accept_cost` (0.8); it never changes ranking or
margins, so provider evidence cannot resolve a geometric tie. Disagreement with decisive geometry produces
`conflicting`, never a silent reassignment.

### 3.6 Decision

1. Generate candidates. 2. Apply gates. 3. Cost. 4. Rank by `(cost, device spatial order, row)` (stable,
deterministic). 5. Margins: `Δ_dev = C(best other device) - C(best)`, `Δ_row = C(other row, same device) - C(best)`.
6. Consistency checks. 7. Decide:

| Condition | Effect |
| --- | --- |
| No ferrule box | `invalid_geometry` |
| No passing candidate | `conflicting` if a provider parent exists, else `unassigned` |
| `Δ_dev < min_device_margin` (0.15) or `Δ_row < min_row_margin` (0.15) or ferrule centre in a boundary zone shared by the best device and another passing device | `ambiguous` |
| Best device not eligible | `insufficient_evidence` |
| Provider parent ≠ best device, provider row ≠ best row, or best row state is `not_visible`/`empty` | `conflicting` |
| Ambiguous boundary (unless enabled), uncertain visibility (if disabled), cost above limit | `insufficient_evidence` |
| Otherwise | `provider_supported` (provider agrees) or `geometry_supported` (no provider parent) |

Precedence: ambiguous > not-eligible > conflicting > insufficient. Only accepted statuses carry
`selected_parent_device_id`/`selected_row`; the schema enforces this and forbids accepted records requiring review.
No one-ferrule-per-terminal or one-ferrule-per-device constraint is applied: associations are independent, so
several wires/labels at one terminal are legitimate.

### 3.7 OCR independence

The association modules never read `text` or `candidates`. A regression test proves identical association
output for three different OCR texts on the same geometry, and that a ferrule labelled `-X2-1` physically above X1
stays with X1 (and is `conflicting` when the provider attributes it to X2).

### 3.8 Terminal slot model

Precedence per device row: administrator definitions (`admin_confirmed`) > verified geometry
(`geometry_verified`, device-relative or pixel intervals) > accepted ferrule associations (`provisional`).
Provisional clustering sorts accepted ferrules by `u` and merges a ferrule into the previous cluster when
`|I_a ∩ I_b| / min(|I_a|, |I_b|) ≥ cluster_merge_overlap` (0.5); ratios above `cluster_conflict_overlap` (0.15)
but below the merge ratio create separate slots flagged `ambiguous_cluster`. Provisional slots have
`physical_terminal=false`, no `capacity` and no `expected_ferrule_count` (schema-enforced). Missing positions are
never interpolated and ferrule text is never parsed for terminal counts.

Tolerance: each interval extends by `tolerance_fraction · width`, capped at the midpoint of the gap to its
neighbour; overlapping neighbours get no extension and are flagged `overlapping_region`. Spacing statistics
report pitches, mean and coefficient of variation (`nonuniform_spacing_cv`). The connection region is
`[u_min, u_max] × [v band of the row]`, projected to pixels.

Identifiers: device key `REF-D01`, slot `REF-D01-U01` (prefix configurable). They are reference-scoped, derived at
reference generation and stored; inspection-time indexes are never used. The model stores
`reference_id`, `reference_version`, `perception_sha256`, `spatial_sha256`, `image_sha256`, and a
`model_sha256` over its full content. The schema rejects slot IDs that collide with observation IDs.

### 3.9 Slot localization

```math
d = \frac{|u - u_c|}{(u_{max} - u_{min})/2}
```

Candidates are slots whose tolerance interval contains `u`, ranked by `(d, position)`. Margin below
`localization_min_margin` or overlapping regions → `ambiguous`; outside all tolerances → `outside_slots`.
A slot is `localized` with `confirmed=true` only for a verified/admin slot, an accepted spatial association to the
mapped device and row, reliable device geometry and an unflagged slot; otherwise `candidate_only` or
`association_not_confirmed`. `localize_inspection` verifies the model integrity and expected reference before any
work, lists `slots_without_observation`, and always reports `absence_confirmed=false` and
`defects_determined=false`. Device mapping (`REF-Dxx` → inspection `Dyy`) must come from a verified source;
Phase 2 does not match devices.

### 3.10 Reference quality

Issue severities `info`, `provisional`, `review`, `invalid`; status precedence
`invalid > needs_review > provisional > verified`. `auto_approved` is always `false`.
Codes include `MISSING_DEVICE_LABEL`, `AMBIGUOUS_DEVICE_BOUNDARY`, `MISSING_GEOMETRY`, `POOR_IMAGE_QUALITY`,
`UNCERTAIN_FERRULE_OWNERSHIP`, `OVERLAPPING_SLOT_REGIONS`, `AMBIGUOUS_SLOT_CLUSTER`, `UNVERIFIED_SLOT_POSITIONS`,
`INCOMPLETE_ROW_VISIBILITY`, `PARTIAL_DEVICE_EXCLUDED`, `NO_ELIGIBLE_DEVICES`, `CAPACITY_EXCEEDED`,
`UNLOCALIZED_FERRULE`, `REFERENCE_IMAGE_MISMATCH`, `ROW_COUNT_ASYMMETRY` (info), `NONUNIFORM_SPACING` (info).

### 3.11 Topology profiles

`terminal_block_group` (variable positions, independent rows), `mcb_logical_device` (one logical device, poles
are slots, no assumed lower counterpart), `independent_fuse_holder` (one model per holder, no fixed connection
count), `generic_device`. No sample identifiers or counts appear in production code.

## 4. Data contracts

### `panelsight.spatial.v1` (`SpatialEvidence`)

`schema_version`, `algorithm_version`, `config_version`, `config_sha256`, `source` (inspection ID, timestamp,
image name/hash/size, `perception_sha256`), `frames[]` (eligibility, reliability, uncertainty, transform, regions,
neighbours), `boundary_zones[]`, `associations[]`, `summary`, `issues[]`, `needs_review`,
`connectivity_proven=false`, `additional_ai_requests=0`, `metrics` (excluded from `canonical_dict()` and
`content_sha256()`).

`FerruleAssociation`: `obs_id`, `location`, `source_path`, `ocr_text` (informational),
`ocr_used_for_association=false`, `phase1_association`, `original_parent_device_id`,
`provider_parent_device_id`, `provider_row`, `ferrule_box_px`, `candidates[]` (device, row, eligibility, gates,
rejection reasons, rank, provider match flags, features, weighted components, cost),
`candidate_parent_device_ids`, `candidate_rows`, `best_device_obs_id`, `best_row`, `selected_parent_device_id`,
`selected_row`, `status`, `cost`, `components`, `device_margin`, `row_margin`, `relative`, `reasons[]`,
`needs_review`, `evidence_basis="label_box_geometry"`, `connectivity_proven=false`.

### `panelsight.terminal_slots.v1`

Inputs: `AdminSlotDefinition`, `VerifiedTerminalGeometry` (strict). Output `TerminalSlotModel`:
`reference` (`ReferenceIdentity`), `source`, `devices[]` (`DeviceSlotModel` → `upper`/`lower` `RowSlotModel` →
`TerminalSlot`), `excluded_devices[]`, `quality`, `observation_ids`, `model_sha256`.
`TerminalSlot`: `slot_id`, `reference_device_key`, `reference_device_obs_id`, `row`, `position_index`, `u_center`,
`u_min`, `u_max`, `tolerance_u_min/max`, `v_min/max`, `connection_region_px`, `expected_ferrule_obs_ids`,
`observed_ferrule_count`, `expected_ferrule_count`, `capacity`, `visibility`, `evidence_source`,
`verification_status`, `physical_terminal`, `uncertainty`, `needs_review`.
Localization: `SlotLocalizationResult` with `SlotLocalization` records (`candidates`, `selected_slot_id`,
`confirmed`, `margin`, `status`, `geometry_reliability`, `reasons`).

## 5. Public interfaces (independent of Django and ABBY)

```python
from spatial_engine import (
    SpatialAssociationEngine, analyze_spatial,              # spatial association
    save_spatial_evidence, load_spatial_evidence, verify_spatial_source,
    generate_terminal_slot_model, load_terminal_slot_model,  # Golden Reference slots
    localize_ferrule, localize_inspection, project_slots, check_reference,
    SpatialConfig, load_spatial_config,
)
from spatial_engine.evaluation import SpatialTruth, evaluate_spatial
from spatial_engine.annotation import annotate_spatial

ev = analyze_spatial(perception, config=None, image=None, orientations=None)
model = generate_terminal_slot_model(ref_perception, ref_spatial, reference_id=..., reference_version=...,
                                     admin_definitions=[...], verified_geometry=[...], reference_image=None)
res = localize_inspection(model, inspection_spatial, {"REF-D01": "D01"}, expected_reference=model.reference)
overlay_bgr = annotate_spatial(rgb, ev, model)
metrics = evaluate_spatial([(truth, ev)], localizations={truth.image: res})
```

## 6. Dependencies

No new dependencies. Uses Python ≥ 3.11, NumPy, OpenCV (headless), Pydantic v2, standard library and pytest,
all already declared. SciPy is not required (assignment is deliberately not global; clustering is 1-D and
deterministic).

## 7. Integration sequence for Codex

1. Check out `Optimization` at `dd77027`; confirm a clean tree.
2. Copy `spatial_engine/`, `tests/spatial_helpers.py`, `tests/test_spatial_*.py`, `tests/test_terminal_slots.py`,
   `tests/fixtures/spatial/`, `Docs/ADVANCED_INSPECTION_PHASE_02.md`, `Docs/spatial_*.json`,
   `Docs/terminal_slots_v1_example.json` and `implementation.md` into the repository root.
3. `git apply patches/0001-pyproject-register-spatial-engine.patch` (or add `"spatial_engine"` manually).
   Do not commit the `patches/` folder unless desired.
4. Run the offline suite (section 8). Confirm the pre-existing totals plus 88 new tests.
5. Optionally add a README link. Do not wire Phase 2 into Django; that belongs to a later phase.

## 8. Tests

Commands (repository root):

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m pytest -q tests/test_spatial_geometry.py tests/test_spatial_association.py tests/test_terminal_slots.py tests/test_spatial_integration.py
.\.venv\Scripts\python.exe -m pytest -q --tb=short --basetemp (Join-Path (Get-Location) (".pytest-tmp-" + [guid]::NewGuid().ToString("N")))
```

Executed in the development sandbox (Linux, Python 3.12.7, pydantic 2.12.4, NumPy 1.26.4, OpenCV 4.11.0,
pytest 9.1.1; Django 6.0 present, pytest-django absent):

| Suite | Result |
| --- | --- |
| Phase 2 tests (4 files) | 88 passed |
| Phase 1 advanced tests (`test_advanced_perception.py`, `test_advanced_evaluation.py`) | 31 passed (unchanged from baseline) |
| All non-Django tests including Phase 2 | 373 passed, 2 skipped, 2 failed, 1 error |

The 2 failures (`tests/test_fixtures.py`) need the binary `tests/fixtures/synthetic_device.png`, which is not in
the packed context, and the 1 error (`tests/comparison/test_migration.py`) needs a pytest-django fixture. Eight
Django test modules could not be collected without pytest-django. These are environment limitations, unrelated to
Phase 2 (no existing file is modified). Requiring Codex integration: the full suite including Django tests on the
Windows `.venv`, and the packaging patch.

Coverage map (requested → test):

| Requirement | Test |
| --- | --- |
| Single MCB / 3 TB groups / 5 fuses | `test_single_device_multipole_mcb`, `test_three_adjacent_terminal_block_groups_have_independent_rows`, `test_five_adjacent_fuse_holders` |
| OCR prefix rule | `test_ocr_text_never_determines_physical_owner`, `test_ocr_matching_device_label_does_not_rescue_wrong_physical_position`, `test_association_is_invariant_to_ocr_text` |
| Near-equal scores / tie | `test_equal_scores_remain_ambiguous_with_stable_tie_break`, `test_provider_agreement_cannot_break_a_geometric_tie` |
| Incorrect provider parent | `test_incorrect_provider_parent_is_reported_not_reassigned` |
| Global unassigned / Phase 1 candidate parent | `test_globally_unassigned_*`, `test_phase1_candidate_parent_is_considered_but_not_trusted` |
| Boundaries / displaced / overlap | `test_ferrule_near_adjacent_boundary`, `test_angled_or_displaced_label_between_devices_is_ambiguous`, `test_overlapping_device_regions_generate_competing_candidates` |
| Invalid boxes / partial devices / hidden rows | `test_invalid_*`, `test_partial_device_competes_but_is_never_confirmed`, `test_hidden_*` |
| Multiple ferrules / duplicate OCR | `test_multiple_ferrules_per_terminal_and_duplicate_ocr_are_independent` |
| Determinism / scale-translation / preservation | `test_deterministic_repeatability`, `test_scale_and_translation_invariance`, `test_original_perception_is_not_mutated` |
| Slot cases 1–14 | `tests/test_terminal_slots.py` (one test per case, plus pixel geometry, definition validation, projection) |
| Integration | committed fixtures, Phase 1 engine → Phase 2 with call counting, socket/httpx guard, malformed/incomplete evidence, dense crop bound, annotation, CLI, evaluation |

Dense-crop measurement (synthetic, sandbox): 120 devices, 960 ferrules, 3,824 exact candidate pairs, analysis
0.15–0.23 s; slot generation 0.15 s. This is a computational bound check, not an accuracy result.

## 9. Example

Input `Docs/advanced_perception_v2_example.json` (one terminal block, two ferrules) produces
`Docs/spatial_evidence_v1_example.json`. Excerpt:

```json
{"obs_id": "D01-U01", "ocr_text": "-X1-1", "ocr_used_for_association": false,
 "provider_parent_device_id": "D01", "status": "provider_supported",
 "selected_parent_device_id": "D01", "selected_row": "upper", "cost": 0.1875,
 "components": {"horizontal": 0.0, "boundary": 0.1875, "row": 0.0, "overlap": 0.0, "uncertainty": 0.0},
 "relative": {"u": 0.5, "v": -0.375, "row_side": "upper"},
 "candidates": [{"row": "upper", "rank": 1, "cost": 0.1875},
                {"row": "lower", "passed_gates": false, "rejection_reasons": ["ROW_SIDE_GATE"]}],
 "needs_review": false, "connectivity_proven": false}
```

`Docs/terminal_slots_v1_example.json` shows the resulting reference model: two `provisional` slots
(`REF-D01-U01`, `REF-D01-L01`), quality `provisional`, `auto_approved=false`.

## 10. Known limitations

- Ferrule label centres are not wire connection points; angled wires, displaced labels and crossing wires can make
  the nearest plausible device wrong. Such cases are treated conservatively (ambiguity, conflict) but cannot be
  excluded by box geometry alone. `connectivity_proven` is always false.
- Axis-aligned boxes: rotation is applied only when supplied or reliably measured; W and H remain axis-aligned
  extents, and perspective is not modelled.
- Default weights and thresholds are engineering defaults derived from normalized geometry and the Phase 1
  implausibility limits. They are not calibrated on verified real images; no accuracy is claimed.
- `row_state` `empty`/`not_visible` with an observed ferrule is treated as a conflict, which can raise the review rate
  when the provider row states are unreliable.
- Device mapping between reference and inspection is an input; device matching, comparison and defect decisions are
  deferred to later phases.
- The OpenCV orientation estimator assumes visible straight structural edges on the device body.

## 11. Configuration and calibration

Defaults: `Docs/spatial_config.example.json`. Load with `load_spatial_config(path)`; every result records
`config_version` and `config_sha256`.

Calibration procedure:

1. Collect crops for each device type, run Phase 1, and manually create `SpatialTruth` files
   (`verified: true`, parent keys, rows, `physically_ambiguous` for cases a human cannot decide, optional slot IDs).
2. Run `python -m spatial_engine evaluate` with the default config; record metrics per device type.
3. Primary objective: `incorrect_acceptance_rate` and `false_certainty_rate` at (or near) zero. Secondary:
   `coverage`, then `ambiguity_rate`.
4. Tune per-type profiles first (`max_horizontal_outside`, reaches, `boundary_zone_fraction`), then margins, then
   weights. Keep `max_accept_cost_corroborated ≥ max_accept_cost` (validated).
5. Validate on a held-out verified set; version the configuration file and keep its hash with each result.
