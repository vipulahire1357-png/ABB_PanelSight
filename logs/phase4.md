# ABB PanelSight — Phase 4: Hierarchical Deterministic Comparison Engine

## ROLE

Act as a senior computer vision engineer, industrial inspection architect and Python software engineer.

Develop a production-oriented, deterministic hierarchical comparison engine specifically for ABB PanelSight.

Repository:
https://github.com/vipulahire1357-png/ABB_PanelSight.git

Branch: Optimization

Baseline commit: f8e7ea1813fa931770ac6c10a15717c74cc2f88b

If direct repository access is unavailable, use the supplied latest repository context and source files. Do not invent existing interfaces, module names or schema fields. Request missing essential source files if necessary.

## 1. PROJECT CONTEXT

The following advanced development phases have been implemented:

- Phase 1: Hierarchical multi-device perception.
- Phase 2: Spatial Intelligence and Terminal Slot Engine.
- Phase 3: Adaptive Visual Verification.
- Phase 3.5: Advanced validation, inspection summary and deterministic OpenCV annotation.

The system uses ABBY with the configured Gemini model for visual perception.

Our target devices are strictly:

- Terminal block groups.
- Miniature Circuit Breakers (MCB).
- Fuse holders.

Golden References and Inspection crops may contain one or multiple individual devices.

The existing legacy comparison engine does not fully support hierarchical PerceptionV2 results.

In the current baseline, `comparison_engine/input_validation.py` explicitly returns `UNSUPPORTED_SCHEMA` for hierarchical comparison.

Your objective is to develop the advanced hierarchical comparison functionality that resolves this limitation.

## 2. ENGINEERING PHILOSOPHY

AI provides visual observations.

Geometry establishes physical relationships.

Golden References establish expected configurations.

Deterministic algorithms establish inspection verdicts.

Do not use an LLM to make final comparison decisions.

The Phase 4 comparison engine must operate offline without additional ABBY or Gemini API calls.

Never infer missing objects solely because the visual model failed to detect them.

## 3. AUDIT EXISTING IMPLEMENTATION

Study the existing contracts and reusable functionality, particularly:

- `inspection_engine/v2_schemas.py`
- `inspection_engine/v2_labels.py`
- `inspection_engine/v2_review.py`
- `spatial_engine/`
- `spatial_engine/terminal_slots.py`
- `spatial_engine/slot_schemas.py`
- `spatial_engine/slot_localization.py`
- `adaptive_verification/`
- `adaptive_verification/schemas.py`
- `adaptive_verification/reconcile.py`
- `comparison_engine/`
- `comparison_engine/input_validation.py`
- `comparison_engine/engine.py`
- `comparison_engine/schemas.py`

Also study the Phase 1, Phase 2, Phase 3 and Phase 3.5 development reports.

Reuse implemented algorithms wherever appropriate.

Do not rebuild the perception, spatial association, terminal slot or adaptive verification engines.

## 4. REQUIRED COMPARISON ARCHITECTURE

Develop the following interconnected components.

### Module A — Evidence Validation

Accept and validate:

- Golden Reference hierarchical perception.
- Inspection hierarchical perception.
- Reference and inspection spatial evidence.
- Golden Reference terminal slot model.
- Optional adaptive verification evidence.
- Reference and inspection image identities.
- Reviewed OCR corrections and their audit records.

Verify:

- Schema compatibility.
- Image hashes.
- Golden Reference identity and version.
- Evidence source bindings.
- Spatial and verification digests.
- Observation identities.
- Coordinate conventions.
- Configuration compatibility.

Reject corrupted, inconsistent or tampered evidence.

Never modify original perception or historical evidence.

### Module B — Multi-Device Correspondence

Match every individual Golden Reference device to its corresponding Inspection device.

Use:

- Device type.
- Physical position.
- Relative device geometry.
- Device size and orientation.
- Neighboring device arrangement.
- Reliable device label OCR as corroborating evidence.

Implement deterministic one-to-one assignment using appropriate cost-based matching algorithms.

Prefer geometry before OCR when establishing physical correspondence, so that wrong or swapped identification labels remain detectable.

Support:

- Matched devices.
- Unmatched reference devices.
- Unmatched inspection devices.
- Duplicate labels.
- Missing labels.
- Partial devices.
- Ambiguous correspondence.
- Different crop dimensions and camera alignment.

Never match devices by array index or OCR text alone.

Never force ambiguous device matches.

### Module C — Device Label Comparison

For every reliably matched device, independently compare the expected and observed physical device label.

Detect:

- Correct device label.
- Wrong device label.
- Missing device label.
- Swapped device labels.
- Duplicate device labels.
- Unreadable device label.
- Uncertain label association.

A device without a yellow identification label must remain part of the comparison.

A confirmed missing label requires reliable evidence that the expected label area is visible and empty.

An occluded or unreadable label must not be classified as confirmed missing.

### Module D — Device-Relative Coordinate Normalization

Reuse Phase 2 geometry and device-relative coordinate systems.

Account for:

- Translation.
- Image scale.
- Device orientation.
- Crop offsets.
- Moderate perspective differences where supported by reliable evidence.

Transform reference terminal positions into Inspection coordinates.

Maintain the distinction between observed geometry and projected expected geometry.

Never fabricate observed bounding boxes.

### Module E — Hierarchical Terminal Slot Matching

Reuse the existing `TerminalSlotModel` and localization utilities.

For every matched logical device:

1. Identify its reference upper terminal slots.
2. Identify its reference lower terminal slots.
3. Localize the corresponding Inspection ferrules.
4. Match ferrules to physical terminal positions.
5. Compare OCR identities after spatial correspondence has been established.

Use deterministic one-to-one observation matching, or verified slot capacity where multiple ferrules are permitted.

Respect:

- Device boundaries.
- Upper and lower rows.
- Terminal position and order.
- Slot tolerances.
- Association reliability.
- Verified slot capacity.
- Existing administrator-confirmed and provisional slot distinctions.

Do not match ferrules across devices merely because their OCR IDs are identical.

Never assume that a provisional slot derived from observed ferrules represents a verified physical terminal.

### Module F — Defect Classification Engine

Detect the following conditions.

**Device defects:**

- Missing device.
- Extra device.
- Wrong device type.
- Missing device label.
- Wrong device label.
- Swapped device labels.

**Ferrule defects:**

- Missing ferrule.
- Extra ferrule.
- Wrong ferrule ID.
- Wrong terminal position.
- Swapped ferrules.
- Ferrule connected to the wrong device.
- Ferrule connected to the wrong row.

**Review conditions:**

- Unreadable OCR.
- Ambiguous device mapping.
- Uncertain ferrule association.
- Partial visibility.
- Occlusion.
- Unreliable alignment.
- Suspected missing ferrule.
- Duplicate detection.
- Conflicting verification evidence.
- Incomplete inspection coverage.

Every finding must include supporting evidence, affected device identity, expected and observed values, and a machine-readable reason code.

Do not classify an apparent relocation as a confirmed swap unless both correspondences and identities are independently reliable.

Avoid reporting the same underlying physical defect multiple times.

### Module G — Evidence-Based Missing Object Detection

This is a critical industrial reliability requirement.

An unmatched reference device or terminal slot does not automatically mean that the device or ferrule is missing.

A confirmed missing ferrule requires:

- Reliable device correspondence.
- Reliable reference terminal geometry.
- Reliable expected position projection.
- Sufficient visibility of the expected connection area.
- Positive evidence that the expected connection is empty.
- No conflicting or ambiguous observations.

Use available source-bound verification evidence and explicitly verified administrator evidence where supported.

If Phase 3 cannot establish the required absence evidence, return SUSPECTED_MISSING_FERRULE or REVIEW.

Do not weaken the existing Phase 2 and Phase 3 integrity rules.

An empty observation array is not proof of a missing component.

Apply equivalent evidence requirements to missing devices and extra devices.

### Module H — Deterministic Decision Engine

Generate hierarchical results at:

- Ferrule level.
- Terminal slot level.
- Device label level.
- Individual device level.
- Complete inspected crop level.

Support four overall verdicts:

- PASS: All required observations are reliably matched and verified, with no unresolved defects or uncertainties.
- FAIL: At least one independently confirmed defect exists.
- REVIEW: Evidence is insufficient or conflicting, without a confirmed defect.
- ERROR: Processing failure, invalid input or integrity failure.

A confirmed defect remains visible even when other observations require review.

An invalid or incomplete comparison must never produce PASS.

No device may be silently excluded from verdict aggregation.

## 5. PRACTICAL EXAMPLE

Golden Reference:

Device X1:
- Upper terminal 1: -X1-1
- Upper terminal 2: -X1-2

Device X2:
- Upper terminal 1: -X2-1
- Upper terminal 2: -X2-2

Inspection:

Device X1:
- Upper terminal 1: -X1-2
- Upper terminal 2: -X1-1

Device X2:
- Upper terminal 1: -X2-1
- Upper terminal 2: No observed ferrule

Expected behaviour:

- Detect swapped ferrules on X1 when both physical positions and OCR identities are reliable.
- Identify X2 terminal 2 as suspected missing.
- Upgrade the suspected missing ferrule to a confirmed missing ferrule only when valid absence evidence exists.
- Generate independent findings for each affected device.
- Produce the correct aggregate verdict with all supporting evidence.

Do not hardcode this example.

## 6. STRUCTURED OUTPUT

Develop versioned Pydantic models for hierarchical comparison results.

Include:

- Comparison identity and schema version.
- Algorithm and configuration versions.
- Reference and inspection identities.
- Evidence digests.
- Device correspondence results.
- Per-device label comparison.
- Upper and lower terminal slot results.
- Expected and observed OCR values.
- Expected and observed bounding boxes.
- Defects and review findings.
- Unmatched devices and observations.
- Per-device verdicts.
- Overall crop verdict.
- Summary statistics.
- Processing metrics.

Ensure deterministic ordering, reproducible substantive results and JSON serialization.

Do not break existing single-device comparison schemas.

## 7. VISUALIZATION

Develop deterministic OpenCV comparison annotations.

Highlight:

- Confirmed defects in red.
- Review-required observations in amber.
- Successfully matched observations in green.
- Projected missing positions using distinct dashed outlines.

Clearly distinguish actual observed objects from expected projected positions.

Use existing annotation utilities where possible.

Do not use generative image models.

## 8. TESTING REQUIREMENTS

Create comprehensive offline unit and integration tests covering:

1. Correct single MCB comparison.
2. Multi-device terminal block comparison.
3. Five independent fuse holders.
4. Missing and wrong device labels.
5. Swapped device labels.
6. Missing ferrules with confirmed absence.
7. Suspected missing ferrules without absence evidence.
8. Extra ferrules and devices.
9. Wrong ferrule IDs.
10. Swapped upper or lower ferrules.
11. Ferrules associated with the wrong device.
12. Duplicate OCR IDs.
13. Multiple ferrules at verified multi-capacity terminals.
14. Unreadable OCR.
15. Partial visibility and occlusion.
16. Translated, scaled and rotated crops.
17. Ambiguous device correspondence.
18. Incorrect Golden Reference version.
19. Tampered evidence and invalid digests.
20. Deterministic repeatability and zero source-evidence mutation.

Test that no incomplete, corrupted or unsupported comparison can produce a false PASS.

Use synthetic and existing repository fixtures.

Do not make live API calls.

Report exact test commands and actual test results. Do not claim tests were executed if the environment prevents execution.

## 9. DEVELOPMENT BOUNDARIES

Develop Phase 4 as an isolated, reusable Python package, preferably `hierarchical_comparison/`, unless the existing architecture provides a more appropriate non-conflicting location.

This is a module development task, not complete application integration.

Do not modify:

- Django views or templates.
- Database models or migrations.
- Authentication.
- Existing Golden Reference records.
- Inspection history.
- ABBY configuration.
- Existing legacy comparison functionality.

Where existing application files require integration changes, describe them precisely in the integration guide. Codex will implement those changes in the actual repository.

Avoid unnecessary dependencies and excessive architectural complexity.

## 10. FINAL DELIVERABLES

Generate a downloadable ZIP named:

ABB_PanelSight_Phase_04_Hierarchical_Comparison.zip

The ZIP must contain:

- Complete Phase 4 implementation files.
- All new tests and required fixtures.
- Configuration files, if necessary.
- Public Python interfaces.
- Usage examples.
- README.md.
- INTEGRATION_GUIDE.md.
- PHASE_04_IMPLEMENTATION_REPORT.md.

Preserve repository-relative directory structure.

Do not include the complete repository, existing unrelated files, API keys, virtual environments, caches, databases or production inspection data.

The integration guide must provide Codex with:

- Exact source-file placement.
- Existing interfaces consumed by Phase 4.
- Required modifications to existing comparison routing.
- Replacement of the hierarchical UNSUPPORTED_SCHEMA restriction.
- Schema compatibility strategy.
- Golden Reference and Inspection evidence requirements.
- Result presentation and persistence requirements.
- Test commands.
- Rollback instructions.

Identify any limitations caused by missing repository context or unavailable test capabilities.

Provide the actual downloadable ZIP as the final deliverable, not merely code snippets or a proposed implementation.

Develop the module completely.