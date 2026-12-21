# ABB PanelSight — Phase 5: Final Comparison Optimization, Application Integration and Production Readiness

## ROLE

Act as a principal computer vision engineer, industrial inspection specialist, mathematical optimization engineer and senior Django software architect.

Your task is to develop the final optimization package for ABB PanelSight, preparing it for controlled factory-floor pilot deployment and subsequent production qualification.

Repository:
https://github.com/vipulahire1357-png/ABB_PanelSight.git

Branch: Optimization

Baseline commit: c8b58103cb8d210754edb96280525fee1bef79ba

If repository access is unavailable, use the supplied repository context and request missing essential source files.

Do not invent existing functions, interfaces, schemas or application behaviour.

## 1. CURRENT PROJECT STATUS

The following advanced inspection phases are completed:

- Phase 1: Hierarchical multi-device perception.
- Phase 2: Spatial intelligence and terminal slot modelling.
- Phase 3: Adaptive visual verification.
- Phase 3.5: Visualization, validation and inspection summaries.
- Phase 4: Hierarchical deterministic comparison and application integration.

Phase 4 reports 648 passing tests, zero failures and three skipped tests. These results are not evidence of real-world visual inspection accuracy.

Phase 5 is the final development phase.

Do not rebuild the entire application.

Optimize the existing architecture, remove unnecessary complexity, improve comparison accuracy and reduce unnecessary manual reviews.

## 2. PRIMARY OBJECTIVE

Develop a reliable, positive-match-first inspection engine.

The administrator-approved Golden Reference is the final source of truth.

Comparison must primarily evaluate:

1. Individual device identity.
2. Device identification label.
3. Number of upper ferrules.
4. Number of lower ferrules.
5. Left-to-right upper ferrule sequence.
6. Left-to-right lower ferrule sequence.
7. Device-relative ferrule position.
8. Vertical distance from the device body.
9. Relative distance between neighboring ferrules.
10. Physical device-ferrule association.

If the approved expected arrangement matches the observed arrangement within validated tolerances, the system must confidently return MATCH and PASS.

Do not generate REVIEW merely because an optional verification operation was not performed.

Do not generate defects merely because bounding boxes differ slightly.

Equally, never return PASS for unreadable required IDs, incomplete coverage or unresolved material uncertainty.

## 3. AUDIT THE CURRENT IMPLEMENTATION

Analyze the actual repository, particularly:

- inspection_engine/
- spatial_engine/
- spatial_engine/geometry.py
- spatial_engine/slot_localization.py
- spatial_engine/terminal_slots.py
- adaptive_verification/
- hierarchical_comparison/
- hierarchical_comparison/comparison.py
- hierarchical_comparison/correspondence.py
- hierarchical_comparison/alignment.py
- hierarchical_comparison/config.py
- hierarchical_comparison/schemas.py
- webapp/services/phase4.py
- webapp/services/comparison.py
- webapp/services/perception.py
- webapp/services/absence_review.py
- Golden Reference approval workflow.
- Inspection Results and History.

Read:

- Docs/PHASE_04_INTEGRATION_REPORT.md
- Docs/PHASE_04_APPLICATION_INTEGRATION.md

Identify the actual causes of excessive REVIEW, incorrect defects and false rejections.

Specific baseline concerns:

- `provisional_slot_policy` defaults to `review`.
- Slot localization primarily ranks horizontal coordinates.
- Vertical reference geometry is used for projection but needs evaluation as part of positive matching.
- Image quality warnings may trigger review without determining their actual impact on required observations.
- Missing device and ferrule confirmation depends on administrator attestations.
- Multiple individual terminal confirmations increase administrator workload.

Address the causes instead of simply suppressing warnings.

## 4. MODULE A — APPROVED GOLDEN REFERENCE WIRING SIGNATURE

Develop an immutable, versioned wiring signature based on the final reviewed Golden Reference.

For every logical device, store:

- Device type and physical bounding box.
- Approved device ID.
- Device label position.
- Ordered upper ferrule observations.
- Ordered lower ferrule observations.
- Expected physical ferrule count for each row.
- Device-relative ferrule coordinates.
- Expected horizontal and vertical position tolerances.
- Relative spacing between neighboring ferrules.
- Terminal positions and capacities where verified.
- Row visibility and completeness.
- Reference approval provenance.

Sort ferrules spatially from left to right in the normalized device coordinate frame, never by OCR text or provider array order.

Preserve repeated ferrule IDs as separate physical observations.

For example:

Device X1:

Upper sequence: [-X1-1, -X1-2, -X1-3]

Lower sequence: [-X1-1, -X1-2, -X1-3]

Expected upper count: 3

Expected lower count: 3

Support single devices and multiple devices within one crop.

Bind the signature to the exact approved Golden Reference version, canonical image, perception and correction history.

Do not modify historical reference records in place.

Distinguish an approved observed wiring arrangement from independently verified physical terminal geometry. Approval of observed ferrule positions must not fabricate terminal geometry or expected empty terminals.

## 5. MODULE B — DEVICE-RELATIVE GEOMETRIC COMPARISON

Reuse and optimize the existing Phase 2 DeviceFrame implementation.

Given a device bounding box:

- Device width W = x_max − x_min.
- Device height H = y_max − y_min.
- Normalize coordinates into a device-aligned coordinate frame.

For every ferrule, calculate:

- Normalized horizontal coordinate u.
- Normalized vertical coordinate v.
- Distance from the corresponding device edge.
- Horizontal containment relative to the device's vertical boundaries.
- Relative ferrule dimensions.
- Distance to adjacent ferrules.

For an upright device:

u = (ferrule_center_x − device_left_x) / W

v = (ferrule_center_y − device_top_y) / H

For upper ferrules, evaluate normalized distance above the upper device edge.

For lower ferrules, evaluate normalized distance below the lower device edge.

Use orientation-aware geometry rather than raw image coordinates for rotated devices.

Create device-relative upper and lower inspection regions using the device's vertical boundaries, expanded only by validated tolerances.

Learn expected vertical bands from the approved Golden Reference.

Compare:

- Absolute normalized horizontal deviations.
- Absolute normalized vertical deviations.
- Relative neighboring ferrule spacing deviations.
- Terminal position intervals.
- Device ownership.
- Row ownership.

Account for ordinary cable and ferrule sleeve movement.

Prefer a reliably visible terminal connection anchor when available. Do not treat the sleeve center as an exact physical connection location when the wire is bent or the connection is concealed.

Do not fabricate connection anchors.

## 6. MODULE C — ADAPTIVE POSITION TOLERANCE

Replace unnecessary rigid position checks with a calibrated tolerance model.

The tolerance model should account for:

- Device dimensions.
- Reference ferrule dimensions.
- Neighboring terminal spacing.
- Camera and crop variation.
- Small rotation and perspective changes.
- Normal ferrule sleeve displacement.
- Observation localization reliability.

Maintain separate configurable tolerances for:

- Horizontal deviation.
- Vertical deviation.
- Neighboring ferrule spacing deviation.
- Device boundary expansion.
- Orientation deviation.

Bound tolerances so that neighboring terminal positions cannot become indistinguishable.

Use local terminal spacing when determining maximum safe horizontal tolerance.

When representative verified reference captures are available, estimate reasonable variation using robust statistics such as median and median absolute deviation.

Do not learn tolerances from potentially defective inspections.

Do not increase tolerances simply to improve PASS rates.

Version, document and validate every threshold.

## 7. MODULE D — POSITIVE MATCH FIRST

Implement a fast, reliable positive-match path.

For every reliably matched device, compare both upper and lower ferrule groups.

A row may return MATCH if:

- The approved expected row is complete.
- Expected and observed physical ferrule counts match.
- All required OCR values are readable and exactly match the approved sequence.
- The physical left-to-right order matches.
- Device-relative horizontal positions are within validated tolerances.
- Vertical distances are within validated tolerances.
- Neighboring ferrule spacing is consistent.
- Physical associations are reliable.
- No conflicting or additional observations exist.
- Required inspection coverage is sufficient.

A device returns PASS when its required device checks and both rows pass.

A crop returns PASS when every required device passes and the complete inventory is accounted for.

An intentionally empty row may match an empty reference row only when its required area is sufficiently visible.

An unobserved row must never pass simply because both arrays are empty.

Do not require a separate AI verification call when the primary inference and deterministic evidence already establish a reliable match.

Do not demand independently verified physical terminal geometry solely to confirm an approved observed wiring sequence.

However, claims about an exact physical terminal must remain within the scope of verified positional evidence.

## 8. MODULE E — INTELLIGENT SEQUENCE MATCHING

When the positive-match path fails, execute detailed comparison.

Implement geometry-constrained, order-preserving sequence alignment.

Evaluate suitable techniques such as:

- Monotonic dynamic programming.
- Edit-distance-inspired sequence alignment.
- Geometry-based one-to-one assignment.
- Existing Hungarian matching where appropriate.

The matching strategy must use physical geometry and ordering before comparing OCR identities.

Support insertions, deletions, substitutions, duplicates and positional changes.

Do not compare solely by list index when counts differ.

For example:

Golden Reference:

[A, B, C, D]

Inspection:

[A, C, D]

Expected interpretation:

B is potentially missing.

Do not incorrectly classify C and D as wrong labels because their array indices shifted.

Likewise:

Golden Reference:

[A, B, C]

Inspection:

[A, Z, C]

If all three physical positions are reliably matched, classify Z as a wrong ferrule ID at B's expected position.

For:

[A, B, C] versus [A, C, B]

Classify swapped ferrules only when both identities and physical positions are independently reliable.

Preserve multi-capacity terminal support. Do not invent a left-to-right order when ferrules share an indistinguishable physical position.

## 9. MODULE F — COMPLETE DEFECT DETECTION

Implement all required defect categories.

| Defect | Required behavior |
|---|---|
| Wrong Device ID | Detect an incorrect ID on a reliably matched physical device |
| Missing Device ID label | Confirm that the visible expected label area is empty |
| Wrong ferrule ID | Identify an incorrect ID at a reliably matched position |
| Swapped ferrules | Identify independently supported positional interchanges |
| Incorrect ferrule position | Detect reliably incorrect terminal placement |
| Extra ferrule | Identify an unexpected distinct physical connection |
| Missing ferrule | Verify physical absence at an expected connection |
| Missing device | Verify absence of an expected physical device |
| Extra device | Identify an unexpected distinct device |
| Unreadable OCR | Perform targeted verification or request review |
| Occluded ferrule | Flag insufficient visual evidence |
| Poor image quality | Request targeted recapture or review when material |

Distinguish incorrectly positioned ferrules from normal variation in sleeve placement.

Never associate an observation with another device solely because its OCR prefix matches that device.

Deduplicate findings. One swapped pair must not unnecessarily generate multiple contradictory wrong-ID and missing-ferrule defects.

## 10. MODULE G — ADAPTIVE EXCEPTION VERIFICATION

Implement verification only for material uncertainties that prevent a reliable comparison verdict.

Use existing adaptive verification infrastructure.

Potential verification targets:

- Unreadable device label.
- Unreadable ferrule.
- Suspected missing ferrule.
- Suspected missing device.
- Suspected duplicate detection.
- Ambiguous device association.
- Materially uncertain connection position.

For suspected missing ferrules and devices, extend the existing verification contract where necessary to inspect the projected expected region.

A confirmed absence requires:

- Reliable reference correspondence.
- Correctly projected expected location.
- Sufficient visibility.
- Positive evidence that the expected connection or device area is empty.
- No conflicting physical observation.

Bind every verification finding to its canonical image, reference version, region and source evidence.

Never treat a failed detection, empty model output or unsupported API response as confirmed absence.

Retain the existing administrator absence attestation mechanism as a fallback.

Use bounded, batched verification requests where supported.

Normal successful matches should require only one primary ABBY inference per crop.

The deterministic comparison engine must make zero AI requests itself. Verification orchestration remains a separate stage.

## 11. MODULE H — OPTIMIZE DECISION LOGIC

Eliminate unnecessary REVIEW verdicts without weakening reliability.

Distinguish:

- Informational findings.
- Harmless geometric deviations.
- Resolved uncertainties.
- Material unresolved uncertainties.
- Confirmed defects.
- Integrity or processing errors.

A warning must not automatically cause REVIEW if it does not affect a required inspection conclusion.

For example, mild brightness variation should not invalidate a reliably readable, fully visible and geometrically consistent inspection.

However, severe blur covering a required label must prevent an automatic PASS.

Do not merely change the global provisional-slot policy from review to compare.

Instead, implement evidence-based acceptance of administrator-approved wiring signatures with reliable counts, sequences, geometry and coverage.

Use the following verdict hierarchy:

ERROR: Invalid evidence or processing failure.

FAIL: At least one independently confirmed defect.

REVIEW: Material unresolved uncertainty, without confirmed defects.

PASS: All required checks are reliably satisfied.

Preserve informational diagnostics without unnecessarily escalating them to review findings.

Record exactly why each device and ferrule matched.

## 12. MODULE I — SIMPLIFY GOLDEN REFERENCE APPROVAL

Optimize the administrator workflow.

When generating a Golden Reference:

1. Detect all individual devices.
2. Display their labels and OCR results.
3. Display ordered upper and lower ferrule sequences.
4. Display expected physical counts.
5. Display proposed geometric tolerance regions.
6. Allow necessary corrections.
7. Allow the administrator to approve the complete reviewed wiring configuration.

Pre-populate reliable proposed counts and observed positions.

Avoid unnecessary manual entry for every ferrule.

Provide explicit confirmation of reference completeness.

Do not silently mark unverified geometry as verified physical terminal geometry.

Preserve the mandatory check for missing or unresolved device identification labels.

Once approved, the reference wiring signature becomes the comparison source of truth for its version.

## 13. MODULE J — APPLICATION INTEGRATION

Integrate all Phase 5 functionality with the existing Django application.

Preserve the current sidebar, ABB branding, UI design and workflow.

Update only necessary direct and indirect dependencies across:

- Inspection Setup.
- Golden Reference generation and approval.
- Inspection processing.
- Panel-level batch inspection.
- Inspection Result and Review.
- Inspection History.
- Comparison persistence.
- Deterministic OpenCV annotation.
- Authorized review and recompilation of results.

The inspector should upload or capture images, crop, submit and inspect.

The application should automatically classify clear matches as PASS and display confirmed defects.

Manual review should be limited to genuinely uncertain cases.

Show per-device and per-row:

- Expected and observed count.
- Expected and observed sequence.
- Position deviations.
- Tolerance results.
- Match status.
- Confirmed defects.
- Review reasons.

Do not display internal technical warnings as operator-facing defects.

Maintain immutable references, inspection evidence, result revisions and historical compatibility.

Continue using ABBY and the existing configured Gemini model.

## 14. MODULE K — PERFORMANCE AND RELIABILITY

Optimize the entire inspection workflow.

Implement or improve where justified:

- Fast positive-match path.
- Efficient geometric computations.
- Reuse of approved reference signatures.
- Evidence-bound deterministic caching.
- Bounded adaptive verification.
- Batch inference and concurrency controls.
- Request timeout handling.
- Provider response validation.
- Graceful handling of rate limits and network failures.
- Idempotent submission.
- Duplicate submission prevention.
- Atomic result persistence.
- Structured logging and operational diagnostics.

Audit authentication, administrator and inspector authorization, image upload security, secret handling, backup and recovery, and deployment configuration.

Do not introduce unnecessary infrastructure, JavaScript frameworks or external dependencies.

Maintain compatibility with the existing Python and Django architecture.

## 15. MODULE L — FINAL VALIDATION AND PILOT BENCHMARK

Create a reproducible validation framework.

Test clean and defective cases for MCBs, fuse holders and terminal blocks.

Include:

- Correct single-device crops.
- Correct multi-device crops.
- Correct sequences with normal geometric variation.
- Wrong device label.
- Missing device label.
- Wrong ferrule ID.
- Swapped ferrules.
- Incorrect terminal position.
- Extra ferrule.
- Missing ferrule.
- Missing and extra devices.
- Duplicate ferrule IDs.
- Repeated identical fuse holders.
- One or more occluded observations.
- Poor image quality.
- Different crop dimensions.
- Scale, translation and rotation.
- Tampered evidence.
- Historical reference compatibility.
- Concurrent and repeated submissions.

Add parameterized and randomized regression tests for sequence insertions, deletions and swaps.

Test that a correctly assembled and fully observable panel reliably returns PASS.

Compare Phase 4 and Phase 5 against identical independently reviewed ground truth.

Measure:

- Device detection precision and recall.
- Device label OCR exact-match accuracy.
- Ferrule detection precision and recall.
- Ferrule OCR exact-match accuracy.
- Device association accuracy.
- Ferrule position matching accuracy.
- Defect-wise precision and recall.
- False PASS rate.
- False FAIL rate.
- Unnecessary REVIEW rate.
- API calls per image.
- Processing latency.
- Inspection throughput.

Report separate results by device type and defect category.

Never invent measurement results.

Use offline fixtures for engineering validation. Perform live model evaluation only with explicit authorization and approved representative panel images.

Define pilot and production acceptance criteria, including minimum sample coverage, acceptable defect escape and false rejection rates, reliability requirements and operator approval.

Do not claim production readiness solely from passing software tests.

## 16. DEVELOPMENT STRATEGY

Optimize the existing modules rather than introduce another redundant comparison engine.

Prefer focused improvements to:

- hierarchical_comparison/
- spatial_engine/
- adaptive_verification/
- inspection_engine/ where necessary.
- Relevant Django services, views and templates.
- Configuration and tests.

Maintain backwards compatibility.

Preserve source evidence and integrity checks.

If schema changes are necessary, version them explicitly with migration and compatibility strategies.

Do not globally suppress REVIEW issues.

Do not artificially improve reported accuracy by relaxing defect detection requirements.

## 17. FINAL DELIVERABLE

Create an actual downloadable ZIP:

ABB_PanelSight_Phase_05_Final_Optimization.zip

Include:

- Complete new and modified implementation files.
- Optimized comparison algorithms.
- Wiring signature functionality.
- Adaptive tolerance configuration.
- Necessary application integration files or precise integration patches.
- Regression and integration tests.
- Benchmark framework.
- Required documentation.
- PHASE_05_IMPLEMENTATION_REPORT.md.
- INTEGRATION_GUIDE.md.
- PILOT_VALIDATION_PROTOCOL.md.
- PRODUCTION_READINESS_CHECKLIST.md.

Maintain repository-relative file paths.

Include only files required for Phase 5.

Do not include the complete existing project, ZIP archives from previous phases, duplicate modules, credentials, production data, virtual environments or caches.

The integration guide must explain exactly how Codex should integrate the package into the current repository, resolve conflicts, run migrations if required, validate compatibility, run tests and clean temporary files.

Do not push changes to GitHub.

Do not stop at a theoretical design.

Deliver the fully developed Phase 5 ZIP package with actual implementation and clearly documented validation limitations.