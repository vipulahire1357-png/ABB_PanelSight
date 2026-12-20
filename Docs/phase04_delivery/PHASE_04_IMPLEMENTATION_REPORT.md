# PHASE 04 implementation report — Hierarchical Deterministic Comparison Engine

Baseline: `vipulahire1357-png/ABB_PanelSight`, branch `Optimization`,
commit `f8e7ea1813fa931770ac6c10a15717c74cc2f88b`. Delivered as the isolated package
`hierarchical_comparison/` (3,270 lines incl. synthetic builders) with 54 offline tests.

## 1. Audit of the baseline

Source read directly from the commit:

- `inspection_engine/v2_schemas.py`, `v2_labels.py`, `v2_review.py`, `schemas.py`, `coordinates.py`
- `spatial_engine/__init__.py`, `engine.py`, `schemas.py`, `slot_schemas.py`, `slot_localization.py`,
  `terminal_slots.py`, `geometry.py`, `config.py`, `association.py`, `candidates.py`,
  `device_regions.py`, `assessment.py`, `topology.py`, `io.py`, `images.py`, `exceptions.py`
- `adaptive_verification/schemas.py`, `reconcile.py`, `Docs/ADVANCED_INSPECTION_PHASE_03.md`
- `comparison_engine/input_validation.py`, `schemas.py`, `exceptions.py`
- `tests/spatial_helpers.py`, `tests/fixtures/spatial/admin_three_terminal_groups.json`, README

Key facts that shaped the design:

| Finding | Consequence |
| --- | --- |
| `load_evidence` raises `UNSUPPORTED_SCHEMA` for any v2 metadata or v2 perception. | Phase 4 is a separate engine; routing happens before the legacy call. |
| `localize_inspection` needs a verified reference→inspection device mapping and raises on non-eligible frames. | Module B produces the mapping; Phase 4 calls `localize_ferrule` per ferrule. |
| `localize_ferrule` confirms only accepted associations on verified slots with reliable geometry; provisional slots give `candidate_only`. | Placement reliability is taken from Phase 2 rather than re-derived. |
| `SlotLocalizationResult.absence_confirmed` is `Literal[False]`. Phase 3 tasks contain no slot-absence check. | Confirmed missing ferrules need a new administrator attestation contract. |
| Phase 3 can resolve an empty label area (`visible_expected_area_empty`). | Used as label absence evidence. |
| `validate_reviewed` replays OCR corrections and forbids geometry edits. | Reused for both sides; corrected observations are flagged `human_correction`. |
| Phase 2 quality flags a reference device without a readable label as `needs_review`. | Phase 4 ignores that specific issue when Phase 1 confirms the label is absent, so unlabeled devices remain comparable and can pass. |

The Phase 1, 2, 3 and 3.5 reports were not read in full; contracts were taken from the source code,
which is authoritative. `comparison_engine/engine.py` (65 KB) and `inspection_engine/annotation.py`
were not read; neither is imported.

## 2. Architecture

```
inputs (paths | bytes | dicts | models)
  -> Module A  evidence.validate_evidence      integrity, identity, version, digests, bindings, config
  -> Module D  alignment.estimate_alignment    global similarity from device boxes (no OCR)
  -> Module B  correspondence.match_devices    cost matrix + Hungarian + margins (OCR = corroboration)
  -> Module C  Comparator._label               label states, swaps, duplicates
  -> Module D/E Comparator._localize_device    device-relative projection + Phase 2 localize_ferrule
  -> Module F  Comparator._classify_slots      in-slot OCR, then swap / relocation / wrong ID
  -> Module G  _missing_ferrule/_missing_device/_extra_*   evidence-gated absence and surplus
  -> Module H  _assemble + schemas validators  ferrule -> slot -> label -> device -> crop verdicts
```

`HierarchicalComparisonEngine.compare` never raises for evidence problems: any `EvidenceError`
or unexpected exception becomes an ERROR result with a single integrity finding.

## 3. Module details

### Module A — evidence validation

Rejects (ERROR) with stable codes: `UNSUPPORTED_SCHEMA` (non-v2 metadata, spatial, slot model),
`REFERENCE_IDENTITY_MISMATCH` (reference ID, project, device class, slot model reference),
`REFERENCE_VERSION_MISMATCH` (inspection binding or slot model version ≠ reference `version`),
`REFERENCE_HASH_MISMATCH` (metadata bytes ≠ bound digest, reference image hash binding),
`IMAGE_HASH_MISMATCH` (image bytes or perception image hash), `CORRECTION_AUDIT_INVALID`,
`PERCEPTION_ERROR`, `INTEGRITY_FAILURE` (spatial, slot model, verification digests),
`EVIDENCE_BINDING_MISMATCH` (spatial source ≠ perception, observation identity sets differ, slot model
not bound to reference perception/spatial/image, verification bound elsewhere, attestation bound
elsewhere, inspection `slot_model_sha256` mismatch), `CONFIGURATION_MISMATCH` (spatial config
digests), `INVALID_ATTESTATION`, `MISSING_EVIDENCE`. Perceptions pass through Phase 2
`coerce_perception` (hash format, box_px ↔ box_ai agreement, coordinate conventions). Spatial evidence
may be bound to the original or the reviewed perception; the binding is recorded. Dictionary metadata
with only a caller-supplied digest is accepted but produces `EVIDENCE_NOT_VERIFIED` (no PASS).
Inputs are deep-copied or re-validated from dumps; tests prove zero mutation.

### Module B — multi-device correspondence

For reference device r and inspection device i, with similarity T (scale s):

```math
c_{ri} = w_p \frac{\lVert T(c_r) - c_i \rVert}{s\,w_r} + w_s\left(\left|\ln\frac{w_i}{s w_r}\right| + \left|\ln\frac{h_i}{s h_r}\right|\right) + w_n\,n_{ri} + w_t\,[\text{type}_r \ne \text{type}_i]
```

{math}n_{ri}{math} compares the normalized offsets to the nearest left and right neighbours. Pairs with
position residual > 0.5 device widths or size term > 0.5 are infeasible. A Hungarian assignment with
unmatched cost 1.0 gives the one-to-one matching. A pair is `matched` only when the alignment is
reliable, {math}c_{ri} \le 0.6{math} and its margin to the best alternative is ≥ 0.15; otherwise it is
`ambiguous` and never used for defects. OCR is reported as `label_corroboration`; it never changes
the assignment, so wrong and swapped labels stay detectable. Array order is never used.

### Module C — device label comparison

Expected state from the reference (`label_assessment`): readable text, confirmed absent (no label
expected) or unreliable (`REFERENCE_INCOMPLETE`). Observed state: readable (OCR ok after human or
Phase 3 resolution), confirmed missing (Phase 1 visible empty area or Phase 3 empty-area decision or
attestation, plus reliable geometry, verified images and complete perception), unconfirmed missing,
occluded (`OCCLUSION`), unreadable, uncertain association, conflicting verification. Reciprocal
mismatches between two compared devices become one `SWAPPED_DEVICE_LABELS`; other mismatches are
`WRONG_DEVICE_LABEL` (with a duplicate flag); OCR-confusable differences are `OCR_CONFUSABLE`
(review). Devices without labels are compared and pass as `CORRECT_NO_LABEL` when both sides confirm
absence.

### Module D — coordinate normalization

Global: hypotheses from same-type device pairs, refined by Umeyama least squares on inliers;
reliability requires ≥ 2 inliers (or a unique single-device hypothesis), inlier fraction ≥ 0.5,
RMS ≤ 0.2 device widths and |rotation| ≤ 15°. Equal-quality periodic hypotheses (identical fuses with
a gap) are ambiguous unless label agreement is decisive (≥ 2 votes and strictly more than the
alternative). Local: Phase 2 `DeviceFrame` of each matched inspection device projects reference slot
intervals (u) and the reference ferrule band (v). Observed boxes are never fabricated; projected boxes
are stored in separate `projected_expected_box_px` fields. If the inspection frame angle disagrees with
the global rotation by more than 2°, placements are uncertain.

### Module E — hierarchical slot matching

Per matched, type-consistent, eligible device: accepted Phase 2 associations of that device are
localized with `localize_ferrule` against the reference row slots. `localized` → verified placement;
`candidate_only` with only `provisional_slot` → provisional; other candidates/ambiguity →
`UNCERTAIN_FERRULE_LOCALIZATION`; outside slots or in an administrator-empty row →
`SUSPECTED_EXTRA_FERRULE`; unmodelled row → `REFERENCE_INCOMPLETE`. Non-accepted associations near
the device are `UNCERTAIN_FERRULE_ASSOCIATION` (or `DUPLICATE_DETECTION`) and block absence decisions
for the slots they overlap. Inside a slot, observed and expected OCR are matched as multisets, so
verified multi-capacity terminals accept several ferrules. Ferrules are never matched across devices.

### Module F — classification (deduplicated)

Order: (A) unreadable/occluded/conflicting OCR consumes one expectation without a defect claim;
(B) reliable leftover observation whose text is unique in reference and inspection and is expected at
exactly one other slot: reciprocal → `SWAPPED_FERRULES`, otherwise by relation
`WRONG_TERMINAL_POSITION` (same row), `FERRULE_WRONG_ROW`, `FERRULE_WRONG_DEVICE`; the origin slot is
`RELOCATED_ELSEWHERE` and linked to the same finding; (C) remaining pairs at one slot →
`WRONG_FERRULE_ID` (or `OCR_CONFUSABLE`); (D) remaining expectations → Module G; (E) remaining
observations → `EXTRA_FERRULE` / `SUSPECTED_EXTRA_FERRULE` / `DUPLICATE_DETECTION`. A defect is
confirmed only when every involved slot is verified, placements are `verified`, OCR is reliable and
no unresolved observation blocks the slot; otherwise `SUSPECTED_FERRULE_DEVIATION` (review).

### Module G — evidence-based absence and surplus

| Claim | Required for confirmation (all) | Otherwise |
| --- | --- | --- |
| MISSING_FERRULE | verified slot, reliable visible device frame, row `present`/`empty`, projection inside crop, orientation consistent, complete perception, verified images, no blocking observation, attestation covering ≥ 60 % of projection | SUSPECTED_MISSING_FERRULE with first failed condition; attestation + conflict → CONFLICTING_VERIFICATION_EVIDENCE; unresolved nearby observation → slot UNCERTAIN linked to that finding |
| MISSING_DEVICE | reliable alignment, projection inside crop, no device or observation in the expected region, complete perception, verified images, device attestation | SUSPECTED_MISSING_DEVICE; outside crop → INCOMPLETE_INSPECTION_COVERAGE |
| EXTRA_FERRULE | verified slot and placement, administrator `expected_ferrule_count`, observed count above it, no duplicate signal, no blocking observation | SUSPECTED_EXTRA_FERRULE or DUPLICATE_DETECTION |
| EXTRA_DEVICE | reliable alignment, fully visible reliable supported device, inverse projection inside reference crop, no reference device there, effective reference quality `verified`, complete perception | SUSPECTED_EXTRA_DEVICE |

### Module H — decisions

Slot, ferrule, label and device verdicts are derived from linked findings: any defect → FAIL; any
review or a non-passing status → REVIEW; else PASS. Crop: ERROR if an error finding exists; FAIL if a
defect exists (review findings stay listed); REVIEW if any review finding, no device, or any device not
PASS; otherwise PASS. Every reference device (modelled or excluded) and every unmatched inspection
device appears in `devices`. The Pydantic validator rejects any record whose status or summary
contradicts its details.

## 4. Output and visualization

`panelsight.hierarchical_comparison.v1` (see `schemas.py`): identity, algorithm/config versions and
digests, all evidence digests, alignment, correspondences with cost breakdown and margin, per-device
label and upper/lower slot results with expected/observed OCR and boxes, findings, unmatched
observations, summary and processing metrics (`additional_ai_requests` is fixed to 0). Finding IDs are
content-derived hashes; ordering is deterministic. The comparison ID defaults to a fingerprint of the
configuration and evidence digests.

`render_comparison` draws solid observed boxes and dashed projected boxes (missing, suspected missing,
relocated-from, expected device) in red/amber/green, with a legend. It is deterministic and does not
modify its input.

## 5. Tests

Command executed in the sandbox (Python 3.12.7, pydantic 2.12.4, numpy 1.26.4, opencv 4.11.0,
Pillow 11.3.0, pytest 9.1.1):

```
PANELSIGHT_LIVE_TESTS=0 python -m pytest -q -p no:cacheprovider tests/hierarchical_comparison
54 passed in 5.32s      (with stand-in repository fixtures present)

# delivered file set copied onto a clean baseline re-creation, fixtures absent:
PANELSIGHT_LIVE_TESTS=0 python -m pytest -q -p no:cacheprovider -rs tests/hierarchical_comparison
52 passed, 2 skipped in 5.17s   (skips: test_hc_repository_fixtures.py, fixtures not present)
```

Additional checks: pyflakes clean; identical substantive result hash under `PYTHONHASHSEED` 1, 999
and random.

| Requirement | Tests |
| --- | --- |
| 1 single MCB | `test_correct_single_mcb_passes` |
| 2 multi-device terminal blocks | `test_multi_device_terminal_blocks_pass_and_are_hierarchical` |
| 3 five fuse holders | `test_five_independent_fuse_holders_and_single_device_failure` |
| 4 missing / wrong labels | `test_missing_and_wrong_device_labels`, `test_device_without_label_remains_compared` |
| 5 swapped labels | `test_swapped_device_labels_reported_once` |
| 6 confirmed missing ferrule | `test_missing_ferrule_confirmed_with_attestation` |
| 7 suspected missing ferrule | `test_suspected_missing_ferrule_without_absence_evidence`, `test_only_missing_without_evidence_is_review_not_fail`, `test_attestation_not_covering_projection_stays_suspected` |
| 8 extra ferrules / devices | `test_extra_ferrule_at_verified_empty_terminal`, `test_extra_device_requires_verified_reference`, `test_missing_device_suspected_then_attested` |
| 9 wrong ferrule ID | `test_wrong_ferrule_id` |
| 10 swapped upper/lower | `test_suspected_missing...` (upper swap), `test_swapped_lower_ferrules` |
| 11 wrong device / row | `test_ferrule_connected_to_wrong_device_reported_once`, `test_ferrule_connected_to_wrong_row` |
| 12 duplicate OCR IDs | `test_duplicate_ocr_ids_are_not_matched_across_terminals`, `test_identical_ids_on_other_device_do_not_cross_match` |
| 13 multi-capacity | `test_multiple_ferrules_at_verified_multi_capacity_terminal` |
| 14 unreadable OCR | `test_unreadable_ocr_is_review_and_human_correction_resolves_it`, `test_adaptive_verification_resolves_and_conflicts` |
| 15 partial / occlusion | `test_partial_visibility_and_occlusion_never_confirm_absence` |
| 16 translated / scaled / rotated | `test_translated_scaled_rotated_crop_passes_with_supplied_orientation`, `test_translation_and_crop_size_change`, `test_rotation_without_device_orientation_is_not_pass`, `test_alignment_recovers_similarity` |
| 17 ambiguous correspondence | `test_ambiguous_device_correspondence_is_review`, `test_periodic_tie_*` |
| 18 wrong reference version | `test_incorrect_golden_reference_version`, `test_reference_identity_and_project_binding` |
| 19 tampering | `test_tampered_images_and_metadata`, `test_tampered_spatial_slot_model_and_bindings`, `test_tampered_perception_and_correction_audit`, `test_tampered_attestation_and_verification`, `test_unsupported_and_missing_evidence` |
| 20 determinism / immutability | `test_deterministic_repeatability_and_zero_mutation`, `test_result_contract_rejects_inconsistent_status` |
| no false PASS | `test_no_corrupted_incomplete_or_unsupported_input_produces_pass`, `test_provisional_slots_never_pass_by_default` |
| other | wrong device type, path inputs, CLI, annotation, routing, assignment, text, config |

## 6. Limitations and conditions

1. Test environment. The sandbox has no repository checkout. Tests ran against functionally faithful
   re-creations of the consumed baseline modules (`inspection_engine` v2 contract, labels, review,
   coordinates; the complete `spatial_engine` association, slot generation and localization logic;
   `adaptive_verification.schemas` including the full plan integrity rules). Non-consumed parts were
   omitted and `spatial_engine.images` was stubbed (Phase 4 never passes images to Phase 2). The suite
   has not yet been executed inside the real repository; run section 7 of the integration guide first.
2. `test_hc_repository_fixtures.py` reads `tests/fixtures/spatial/perception_three_terminal_groups.json`
   and `admin_three_terminal_groups.json`. Here the admin fixture content was the committed one and the
   perception fixture was an equivalent stand-in; the test is skipped if the files are absent.
3. Phase 3 cannot confirm empty terminals or absent devices. Confirmed `MISSING_FERRULE` and
   `MISSING_DEVICE` therefore depend on the new administrator attestation; without it results are
   REVIEW. A future Phase 3 task could supply bound absence evidence through the same gate.
4. Confirmed terminal-level defects need administrator or geometry-verified slots. With provisional
   (label-derived) slots, the default policy produces REVIEW.
5. Global alignment is a similarity transform; perspective is handled only locally by device-relative
   frames. Rotated crops need device orientation in Phase 2 evidence.
6. Thresholds are uncalibrated engineering defaults. Accuracy has not been measured on real crops;
   independently verified ground truth is required.
7. Confirmed `EXTRA_DEVICE` requires an effectively `verified` reference slot model because a missed
   device in the reference perception cannot otherwise be excluded.
8. Attestation digests detect modification only; authorization must be enforced by the application.
9. `inspection_engine.annotation` was not reviewed, so Phase 4 has its own small drawing helpers.
