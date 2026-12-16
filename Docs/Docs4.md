Master Claude Opus prompt — Phase 4
Provide the following prompt and your GitHub repository link to Claude Opus.
:::writing{variant="document" id="83175"}
# ABB PanelSight — Phase 4: Deterministic Industrial Comparison Engine

## 1. Role and objective

Act as a principal computer vision engineer, applied mathematician, algorithm designer, Python software architect and industrial quality inspection systems specialist.

Your task is to design, implement, independently test and deliver **Phase 4 — Comparison Engine** for ABB PanelSight.

The following phases are already completed:

- Phase 1 — Common Inspection Engine.
- Phase 2 — Inspection Setup.
- Phase 3 — Image Preparation and Inspect.

Existing project repository:

https://github.com/vipulahire1357-png/ABB_PanelSight.git

You have read access to the repository and must develop Phase 4 independently within your own execution environment.

You do not have write access to my actual local application.

After completing development, provide a downloadable ZIP containing the complete Phase 4 implementation, tests, integration instructions and `implementation.md`.

I will provide this ZIP to Codex, which has full access to my local project. Codex will merge and integrate your implementation into the existing application.

Your responsibility is to deliver a complete, working, independently testable and integration-ready comparison engine, not merely an architectural proposal.

---

## 2. Fundamental product objective

ABB PanelSight verifies whether an electrical device and its connected ferrules match an administrator-approved Golden Reference.

Phase 2 establishes what should exist.

Phase 3 establishes what actually exists.

Phase 4 must determine:

- Whether the correct device is installed.
- Whether the correct device ID is present.
- Whether the correct ferrules are present.
- Whether ferrules are connected at their expected physical positions.
- Whether ferrules are incorrectly positioned or swapped.
- Whether ferrules are missing.
- Whether unexpected extra ferrules exist.
- Whether observations are ambiguous or require human attention.

The engine must generate explainable, deterministic comparison results and structured defect records.

The fundamental architectural principle is:

**AI for perception. Mathematics and programming for verification. Humans for ambiguity resolution.**

---

## 3. Mandatory repository analysis

Before designing or implementing anything, thoroughly analyze the latest GitHub repository:

https://github.com/vipulahire1357-png/ABB_PanelSight.git

Record the exact branch and commit SHA used as the development baseline.

Study at least:

### Phase 1

- `inspection_engine/engine.py`
- `inspection_engine/schemas.py`
- `inspection_engine/coordinates.py`
- `inspection_engine/validation.py`
- `inspection_engine/sorting.py`
- `inspection_engine/annotation.py`
- `inspection_engine/image_processing.py`
- `inspection_engine/verification.py`
- `inspection_engine/evaluation.py`
- `inspection_engine/config.py`

### Phase 2 and Phase 3

- `webapp/models.py`
- `webapp/views.py`
- `webapp/inspection_views.py`
- `webapp/services/inspections.py`
- `webapp/services/corrections.py`
- `webapp/services/perception.py`
- `webapp/services/storage.py`
- `webapp/services/projects.py`
- Existing Django migrations.
- `tests/test_inspections.py`
- `tests/test_webapp.py`
- Existing Phase 1 tests.
- `pyproject.toml`
- Dependency files.
- `README.md`
- `IMPLEMENTATION_REPORT.md`
- Existing documents under `Docs/`.

Understand the actual implemented architecture, not merely the original development specifications.

Specifically identify:

- Golden Reference metadata contract.
- Inspection metadata contract.
- Original and reviewed perception structures.
- Coordinate conventions.
- Device and ferrule observation identifiers.
- Row visibility states.
- Observation uncertainty flags.
- Manual correction audit formats.
- Reference identity and hash validation.
- Image storage paths.
- Inspection attempt numbering.
- Existing comparison status field.

Where the repository differs from this prompt, use the actual repository as the integration source of truth while preserving the requested behavior.

Do not modify the remote GitHub repository.

---

## 4. Strict scope

Implement Phase 4 only.

Required functionality:

1. Comparison input validation.
2. Golden Reference and inspection evidence loading.
3. Device type and ID comparison.
4. Coordinate normalization.
5. Optional image alignment.
6. Position-aware ferrule correspondence.
7. Missing and extra ferrule detection.
8. Wrong and swapped ferrule detection.
9. Uncertainty propagation.
10. Deterministic PASS, FAIL, REVIEW and ERROR classification.
11. Structured comparison reports.
12. Defect localization metadata.
13. Comparison result persistence integration.
14. Standalone testing and evaluation.
15. Integration documentation for Codex.

Do not implement:

- Phase 5 Inspection Result and Review web page.
- Phase 6 Inspection History interface.
- Phase 7 comprehensive application optimization.
- New Golden Reference creation workflows.
- New associate inspection workflows.
- New AI perception pipelines.
- Unrelated UI changes.
- Analytics dashboards.
- Authentication redesign.
- Full application replacement.

The comparison engine should provide all necessary structured information for Phase 5 to render reports and defect overlays.

---

## 5. Technology requirements

Use the existing Python-based technology stack.

Preferred libraries:

- Python 3.11+.
- NumPy.
- OpenCV.
- Pydantic v2.
- SciPy, only if justified for spatial matching or assignment optimization.
- Pillow, where required.
- Pytest.
- Python standard library.

Django ORM may be used in a thin application integration adapter.

The core comparison engine must be independent of Django.

Do not introduce:

- Additional AI providers.
- Direct Gemini API.
- Google GenAI SDK.
- LLM-based comparison.
- LangChain.
- LangGraph.
- Neural network training.
- YOLO.
- PyTorch.
- TensorFlow.
- GPU requirements.
- Node.js.
- React.
- Unnecessary external dependencies.

The comparison engine must work offline without any ABBY API key, network connection or GPU.

---

## 6. Existing application data contracts

Preserve compatibility with:

```text
panelsight.perception.v1
panelsight.golden_reference.v1
panelsight.inspection.v1
```

The current perception schema contains:

- `device`
- `device_id`
- `upper`
- `lower`
- `unassigned`
- `rows`
- `issues`
- `model_issues`
- `response_flags`
- `image_quality`
- `verification`
- `provider`
- `metrics`
- `status`

Device observations contain properties including:

- `name`
- `status`
- `box_px`
- `box_ai`
- `box_valid`
- `needs_review`
- `issues`

Ferrule and device ID observations contain properties including:

- `obs_id`
- `text`
- `status`
- `row`
- `box_px`
- `box_ai`
- `box_valid`
- `needs_review`
- `provenance`
- `extraction_flags`
- `issues`

Current processing statuses:

```text
COMPLETE
NEEDS_REVIEW
ERROR
```

Current observation statuses:

```text
ok
unreadable
ambiguous
occluded
```

Current row visibility states include:

```text
present
empty
not_visible
partial
```

Verify these contracts against the actual repository.

Do not unnecessarily modify Phase 1 schemas.

Introduce separate comparison-specific models and schemas.

---

## 7. Proposed module architecture

Build a standalone comparison engine package.

Suggested structure:

```text
comparison_engine/
    __init__.py
    __main__.py
    engine.py
    schemas.py
    config.py
    exceptions.py
    input_validation.py
    geometry.py
    alignment.py
    matching.py
    labels.py
    uncertainty.py
    classification.py
    localization.py
    report.py
    evaluation.py
    cli.py
```

Application integration adapter:

```text
webapp/
    services/
        comparison.py
```

Testing:

```text
tests/
    comparison/
        test_input_validation.py
        test_geometry.py
        test_alignment.py
        test_matching.py
        test_labels.py
        test_uncertainty.py
        test_classification.py
        test_localization.py
        test_comparison_engine.py
        test_comparison_integration.py
        fixtures/
```

These module boundaries are proposed, not mandatory.

Simplify or adjust them when justified.

Avoid excessive abstraction.

Keep the comparison algorithm independent of:

- HTTP requests.
- Django views.
- Templates.
- Browser state.
- Database connections.
- ABBY API calls.

---

## 8. Public comparison interface

Provide a clear reusable interface, for example:

```python
from comparison_engine import ComparisonEngine, ComparisonOptions

engine = ComparisonEngine()

result = engine.compare(
    golden_reference=reference_metadata,
    inspection=inspection_metadata,
    reference_image=reference_image,
    inspection_image=inspection_image,
    options=ComparisonOptions(),
)
```

Support the actual application metadata envelopes, not just artificial simplified JSON files.

The core engine should support:

- Validated Pydantic objects.
- Compatible metadata dictionaries.
- Canonical images as bytes, paths or explicitly defined NumPy arrays.

Provide deterministic result serialization.

For example:

```python
result.to_dict()
```

or:

```python
result.model_dump(mode="json")
```

Document the actual chosen interface.

The caller must not need to understand the internal alignment or assignment algorithms.

---

## 9. Evidence and identity validation

Before comparing any observations, validate both evidence records.

Confirm:

- Supported metadata schema versions.
- Valid Golden Reference identity.
- Valid inspection identity.
- Inspection belongs to the exact Golden Reference.
- Project identities match.
- Device Class identities match.
- Golden Reference version matches.
- Reference metadata digest matches the inspection binding.
- Reference image digest matches.
- Canonical image hashes match their metadata.
- Image dimensions match perception metadata.
- Original and reviewed perception describe the same image.
- Observation identifiers are unique.
- Bounding boxes are structurally valid.
- Coordinate conventions are compatible.

Reuse relevant existing validation and storage helpers.

Do not silently load the newest Golden Reference instead of the reference linked to the inspection.

The current `Inspection` model has:

- `golden_reference`
- `panel_id`
- `attempt_number`
- `source_draft`
- `perception`
- `original_perception`
- `metadata`
- `corrections`
- `processing_status`
- `comparison_status`
- `reference_metadata_sha256`
- `reference_image_sha256`

Verify these fields in the latest repository.

### Important historical validation requirement

The existing Phase 3 `validate_reference()` service rejects archived projects because it validates references for new inspection creation.

Phase 4 must distinguish:

- Eligibility to create a new inspection.
- Integrity of historical inspection evidence.

Archiving a project must not invalidate previously submitted inspections or prevent legitimate historical comparisons.

Implement a separate read-only integrity validation mode or appropriately refactor the shared validation logic without weakening Phase 3 restrictions.

### Failure policy

If required evidence is corrupt, missing or inconsistent, return a clearly classified ERROR or REVIEW according to the failure type.

Never return PASS from invalid input.

Never silently reconstruct missing evidence from assumptions.

---

## 10. Golden Reference quality gate

A submitted Golden Reference is not automatically perfect.

Before comparison, validate whether the reference provides sufficient reliable evidence for the expected configuration.

Check:

- Device type is resolved.
- Device ID is resolved.
- Expected ferrule labels are resolved.
- Bounding boxes are valid.
- Exactly one target device is identifiable.
- Required rows are sufficiently visible.
- No unresolved unassigned ferrules.
- No unresolved structural ambiguity.
- No incompatible coordinate metadata.

A row explicitly confirmed as empty may be valid.

A row marked partial or not visible must not be interpreted as having no expected ferrules.

The current Phase 2 workflow may allow certain reviewed visibility dispositions or unassigned observations. Do not assume that every submitted reference is suitable for automatic PASS decisions.

Return a specific reference-quality issue when the expected configuration cannot be established reliably.

Do not modify existing Golden References automatically.

---

## 11. Comparison fundamentals

Do not compare images using raw pixel equality.

Do not directly compare ferrule arrays by index.

Do not match ferrules solely by OCR labels.

Do not treat equal ferrule counts as proof of correctness.

Do not treat different image resolutions as evidence of incorrect installation.

The comparison pipeline must be:

```text
Evidence validation
        |
Golden Reference quality gate
        |
Device observation validation
        |
Coordinate normalization
        |
Optional spatial alignment
        |
Spatial correspondence
        |
Label verification
        |
Missing / extra / wrong / swapped analysis
        |
Uncertainty propagation
        |
Deterministic status classification
        |
Structured comparison result
```

The engine must establish physical correspondence before checking whether labels match.

---

## 12. Coordinate conventions

The existing Common Inspection Engine uses canonical pixel boxes:

```text
[x_min, y_min, x_max, y_max]
```

These coordinates refer to the orientation-corrected canonical cropped image.

They use half-open pixel boundaries.

The provider coordinates use normalized YX coordinates:

```text
[y_min, x_min, y_max, x_max]
```

Do not confuse these conventions.

Use the validated `box_px` coordinates for comparison.

Do not unnecessarily reconstruct pixel coordinates from raw AI coordinates when validated pixel coordinates already exist.

Validate:

- Finite numeric values.
- Correct ordering.
- Positive area.
- Image bounds.
- Coordinate compatibility.
- Appropriate box sizes.

Never fabricate coordinates.

---

## 13. Device-relative spatial normalization

Golden Reference and inspected images may have different:

- Image dimensions.
- Crop margins.
- Device position.
- Camera distance.
- Zoom.
- Aspect ratio.
- Small camera rotations.
- Perspective distortion.

Do not compare absolute image pixel coordinates directly.

Implement a device-relative coordinate representation.

For a device box:

```text
D = [dx1, dy1, dx2, dy2]
```

For a ferrule center:

```text
cx = (x1 + x2) / 2
cy = (y1 + y2) / 2
```

One possible normalized representation:

```text
u = (cx - dx1) / (dx2 - dx1)
v = (cy - dy1) / (dy2 - dy1)
```

Also consider normalized ferrule width and height.

Device-relative values outside the interval 0–1 are legitimate because ferrules can extend beyond the device bounding box.

Do not incorrectly clamp them to the device interior.

Analyze whether device-relative normalization is adequate for the typical crop geometry.

Implement and test invariance to translation and scale.

Consider robust local coordinate frames where the device geometry or camera orientation requires them.

If the device box is missing or unreliable, do not fabricate a reliable normalized coordinate system.

Mark spatial evidence as uncertain or use a separately validated alignment mechanism.

---

## 14. Adaptive spatial alignment

Implement an adaptive alignment strategy that balances:

- Accuracy.
- Precision.
- Recall.
- CPU latency.
- Robustness.
- Maintainability.

Possible methods to evaluate:

- Device bounding-box normalization.
- Similarity transforms.
- Affine transforms.
- ORB feature matching.
- RANSAC.
- Homography.
- Structural feature matching.
- Device-body region registration.
- Geometric consistency of ferrule locations.

Select the simplest reliable approach for each situation.

Do not introduce expensive homography estimation for every image if ordinary device-relative normalization provides sufficiently reliable correspondence.

Suggested hierarchy:

### Level 1 — Device-relative normalization

Use when both device boxes are valid and the geometry is sufficiently consistent.

### Level 2 — Image registration

Use when scale, rotation or perspective changes cannot be handled adequately by Level 1.

Prefer stable device-body features rather than editable OCR text or variable wiring.

### Level 3 — Uncertain alignment

If reliable correspondence cannot be established, return REVIEW rather than forcing a match.

### Alignment quality validation

If image registration is implemented, validate:

- Number of feature matches.
- Inlier count.
- Inlier ratio.
- Reprojection error.
- Spatial distribution of matched features.
- Transform conditioning.
- Scale consistency.
- Rotation plausibility.
- Orientation and reflection.
- Projected device geometry.
- Projected image boundaries.

Reject degenerate or implausible transformations.

Do not allow a mirrored alignment to hide swapped ferrules.

Do not use an arbitrary homography merely because OpenCV successfully returned a matrix.

If required, use deterministic OpenCV settings and seeded estimation so repeated comparisons are reproducible within the documented environment.

Store the alignment method, transformation and quality diagnostics in the comparison result.

Clearly distinguish geometric quality scores from calibrated statistical confidence.

---

## 15. Ferrule correspondence — primary algorithmic requirement

The primary challenge is identifying which observed ferrule corresponds to which expected physical position.

Evaluate suitable algorithms, such as:

- Gated nearest-neighbor matching.
- Hungarian assignment.
- Minimum-cost bipartite matching.
- Order-preserving sequence alignment.
- Dynamic programming with gap penalties.
- Hybrid geometric and ordered matching.

Do not select an algorithm solely because it is mathematically sophisticated.

Consider actual industrial constraints:

- Upper and lower rows are independent.
- Ferrules are normally ordered left to right.
- Adjacent ferrules may be closely spaced.
- Missing ferrules create gaps.
- Extra ferrules create additional observations.
- Ferrules may have slightly shifted coordinates.
- Repeated labels may legitimately occur.
- OCR may be unreadable.
- Detection coordinates may contain errors.
- Physical wiring may be swapped.

### Recommended approach to investigate

Use a hybrid of:

1. Device-relative spatial normalization.
2. Candidate matching gates.
3. One-to-one minimum-cost correspondence.
4. Order and neighborhood consistency.
5. Explicit unmatched expected and observed elements.
6. Ambiguity detection.

Where rows have a strictly ordered physical arrangement, monotonic sequence alignment with explicit insertion/deletion penalties may be preferable to unrestricted assignment.

Explain the mathematical reasoning behind the selected method.

### Matching cost

Use geometry as the primary basis of correspondence.

Potential components:

```text
C(i,j) =
    wx × horizontal_position_distance
  + wy × vertical_position_distance
  + ws × size_difference
  + wo × overlap_distance
  + wn × neighborhood_inconsistency
```

Only include terms supported by reliable evidence.

If OCR labels are used as a secondary disambiguation signal, they must never override a clear physical-position mismatch or cause a swapped-label case to PASS.

Prefer excluding label identity from the authoritative position-matching cost.

### Matching constraints

- Each expected ferrule matches at most one observed ferrule.
- Each observed ferrule matches at most one expected ferrule.
- Upper and lower rows are matched separately.
- Invalid boxes do not participate as reliable geometric matches.
- Unassigned observations remain explicitly uncertain.
- Implausibly distant matches are rejected.
- The algorithm may leave objects unmatched.
- Ambiguous competing assignments must not be forced into a confident result.

Implement deterministic tie-breaking.

Expose matching diagnostics and reasons.

---

## 16. Missing ferrule detection

Example:

```text
Golden Reference: A, B, C, D
Inspection:       A,    C, D
```

Correct output:

```text
A -> MATCH
B -> MISSING
C -> MATCH
D -> MATCH
```

Do not produce cascading wrong-label results by matching raw array indices.

A missing ferrule should be classified as confirmed only when:

- The reference expects that ferrule.
- The expected physical position is reliably established.
- The relevant inspection region is visible.
- Alignment or geometric correspondence is sufficiently reliable.
- No valid observed ferrule occupies that expected position.
- Available evidence supports absence rather than a missed detection.

Important: A ferrule omitted by the AI is not automatically proof that it is physically absent.

If the available metadata and image-quality evidence cannot distinguish absence from a detection failure, classify the observation as REVIEW with a suspected-missing reason.

Do not pretend that metadata alone can prove physical absence in every case.

Preserve expected label, expected position and available supporting evidence.

---

## 17. Extra ferrule detection

Example:

```text
Golden Reference: A, B,    C, D
Inspection:       A, B, X, C, D
```

Correct output:

```text
A -> MATCH
B -> MATCH
X -> EXTRA
C -> MATCH
D -> MATCH
```

An extra ferrule is an independently detected physical observation that cannot be matched to a valid expected position.

Distinguish:

- Confirmed unexpected ferrule.
- Duplicate AI detection of an existing ferrule.
- Unassigned ferrule.
- Uncertain object detection.
- Object belonging to another device.
- Invalid localization.

Do not classify duplicate or unreliable detections as confirmed extra ferrules.

Where evidence is insufficient, classify as REVIEW.

Preserve the actual observed bounding box for future red or yellow defect visualization.

---

## 18. Wrong ferrule detection

Example:

```text
Expected at Upper Position 2: -BAR1-L2
Observed at Upper Position 2: -BAR1-L9
```

If both observations are reliable and physical correspondence is established:

```text
WRONG_FERRULE_ID
```

Preserve:

- Expected observation identifier.
- Observed observation identifier.
- Expected text.
- Actual observed text.
- Expected coordinates.
- Actual coordinates.
- Correspondence evidence.
- Human-readable explanation.

Do not use fuzzy string similarity to automatically accept different electrical identifiers.

For example:

```text
-BAR1-11
-BAR1-17
```

These may be semantically different wires even though the strings are highly similar.

---

## 19. Swapped and misplaced ferrule detection

Example:

```text
Expected positions:

Position 1 -> L1
Position 2 -> L2

Observed positions:

Position 1 -> L2
Position 2 -> L1
```

Correct classification:

```text
Position 1 -> WRONG_POSITION
Position 2 -> WRONG_POSITION
Relationship -> SWAPPED_FERRULES
Overall -> FAIL
```

The fact that both expected labels appear somewhere in the image does not make the assembly correct.

Detect:

- Adjacent swaps.
- Non-adjacent swaps.
- Multi-position permutations.
- Labels present at unexpected positions.
- Cross-row misplacement where supported by reliable evidence.

For swap or permutation reporting, link the affected observations.

Avoid double-counting the same defect as multiple independent manufacturing faults.

Repeated labels require special handling.

Do not assert a specific swap relationship if duplicate labels make it impossible to establish unambiguous identity.

Preserve the underlying position-level mismatch records even when the higher-level swap relationship is uncertain.

---

## 20. Device name and device ID verification

Compare:

- Golden Reference device name.
- Observed device name.
- Golden Reference device ID.
- Observed device ID.

Classify confirmed mismatches as appropriate:

```text
WRONG_DEVICE_TYPE
WRONG_DEVICE_ID
```

Treat Device Class as the selected reference configuration, not necessarily the OCR-extracted device name.

Do not silently replace the observed device type with the selected class.

### Device name normalization

Device names may have equivalent representations, such as:

```text
VMR
Voltage Monitoring Relay
```

Implement conservative configurable normalization or approved aliases.

Do not introduce broad fuzzy semantic equivalence.

If device type equivalence cannot be established, mark REVIEW unless there is sufficient evidence of a genuine mismatch.

### Device ID normalization

Use exact string matching by default.

Preserve:

- Hyphens.
- Leading zeros.
- Prefixes.
- Suffixes.
- Meaningful spaces.
- Case where significant.

Allow narrowly defined, documented normalization policies only where approved.

Never silently equate OCR-confusable characters such as:

```text
O and 0
I and 1
S and 5
B and 8
```

Potential OCR confusions may generate REVIEW information, but not automatic acceptance.

---

## 21. Manual correction handling

The current Phase 2 and Phase 3 workflows preserve both:

- Original AI perception.
- Manually reviewed perception.

The reviewed result is the primary comparison input, subject to reliable audit provenance.

Inspect the current correction formats in:

```text
webapp/services/corrections.py
webapp/views.py
```

Golden Reference corrections and inspection corrections may use different audit field names.

Create a compatibility adapter rather than assuming they are identical.

For each manually corrected observation, validate:

- Observation ID exists.
- Corrected field is permitted.
- Audit history corresponds to the final reviewed value.
- Coordinates remain unchanged.
- Observation identity remains unchanged.
- Original and reviewed metadata refer to the same image.
- Structural evidence has not been altered.

The existing Phase 3 correction service changes label text without necessarily changing the original observation status.

A manually corrected unreadable label may therefore still carry `unreadable`, `needs_review` or related warnings.

Implement an effective observation reliability policy that distinguishes:

- Audited human label correction.
- Unresolved OCR ambiguity.
- Localization uncertainty.
- Occlusion.
- Structural detection uncertainty.

A valid human OCR correction may resolve an OCR-specific issue when the existing review evidence supports it.

It must not automatically resolve:

- Invalid bounding boxes.
- Missing observations.
- Partial visibility.
- Incorrect row assignment.
- Duplicate detections.
- Unreliable image alignment.
- Occluded physical structures.

Do not mutate the original perception metadata.

Preserve every correction in the comparison report.

Manually entered administrator or associate names are attribution, not proof of authenticated identity.

---

## 22. Uncertainty-aware comparison

This is a mandatory requirement.

The engine must distinguish:

1. Confirmed match.
2. Confirmed mismatch.
3. Suspected mismatch.
4. Uncertain observation.
5. Invalid or unavailable evidence.

Evaluate existing fields:

- `status`
- `needs_review`
- `box_valid`
- `issues`
- `extraction_flags`
- `response_flags`
- `model_issues`
- `image_quality`
- `rows`
- `unassigned`
- `provenance`
- Manual correction audit.

Do not use model-reported confidence as a calibrated probability unless proper calibration evidence exists.

If a ferrule is visible but its text is unreadable, its physical presence may be established while its label remains uncertain.

Represent these dimensions separately:

- Presence reliability.
- Localization reliability.
- OCR reliability.
- Correspondence reliability.
- Visibility reliability.

For example:

```text
Expected: L2
Observed object: present
Observed text: unreadable
Position: reliable

Result: REVIEW — UNREADABLE_FERRULE_ID
```

Do not classify unreadable text as a confirmed wrong label.

Do not classify an empty detected array as confirmed absence when the image region is not visible.

Do not treat processing status COMPLETE as proof of correct manufacturing.

---

## 23. Classification taxonomy

Create explicit, stable comparison issue codes.

Suggested confirmed defect codes:

```text
WRONG_DEVICE_TYPE
WRONG_DEVICE_ID
WRONG_FERRULE_ID
WRONG_FERRULE_POSITION
SWAPPED_FERRULES
MISSING_FERRULE
EXTRA_FERRULE
```

Suggested review codes:

```text
UNREADABLE_DEVICE_ID
UNREADABLE_FERRULE_ID
AMBIGUOUS_DEVICE_TYPE
AMBIGUOUS_FERRULE_ID
AMBIGUOUS_CORRESPONDENCE
UNASSIGNED_FERRULE
INVALID_BOUNDING_BOX
DUPLICATE_DETECTION
PARTIAL_VISIBILITY
OCCLUDED_OBSERVATION
SUSPECTED_MISSING_FERRULE
SUSPECTED_EXTRA_FERRULE
UNRELIABLE_ALIGNMENT
REFERENCE_INCOMPLETE
IMAGE_QUALITY_WARNING
UNRESOLVED_MANUAL_CORRECTION
```

Suggested processing error codes:

```text
INVALID_REFERENCE_METADATA
INVALID_INSPECTION_METADATA
REFERENCE_IDENTITY_MISMATCH
REFERENCE_VERSION_MISMATCH
REFERENCE_HASH_MISMATCH
IMAGE_HASH_MISMATCH
MISSING_EVIDENCE
UNSUPPORTED_SCHEMA
COMPARISON_INTERNAL_ERROR
```

Adapt the taxonomy where justified.

Avoid unnecessary overlapping codes.

Every issue should contain:

- Issue code.
- Severity.
- Evidence reliability.
- Expected observation.
- Observed observation.
- Human-readable explanation.
- Relevant coordinates.
- Supporting diagnostics.

Keep confirmed defects separate from uncertainties and operational failures.

---

## 24. Overall comparison status

Use the following logical statuses:

### PASS

Only when:

- Required evidence is valid.
- Golden Reference is sufficiently complete.
- Device type matches reliably.
- Device ID matches reliably.
- Every expected ferrule is reliably matched.
- Every observed ferrule is accounted for.
- All required labels match.
- Required physical positions match.
- No unresolved relevant ambiguity exists.

### FAIL

When at least one confirmed manufacturing mismatch exists.

Examples:

- Confirmed wrong device.
- Confirmed wrong device ID.
- Confirmed wrong ferrule ID.
- Confirmed swapped ferrule.
- Confirmed missing ferrule.
- Confirmed extra ferrule.

Retain any additional uncertainties.

### REVIEW

When no confirmed defect has been established, but available evidence is insufficient for PASS.

Examples:

- Unreadable label.
- Occlusion.
- Uncertain geometric matching.
- Incomplete reference.
- Potential missing or extra observation.

### ERROR

When comparison cannot be performed reliably due to an operational or data-integrity failure.

Examples:

- Invalid metadata.
- Missing required files.
- Reference hash mismatch.
- Unsupported schema.
- Internal processing failure.

### Priority

For otherwise valid evidence:

```text
Confirmed defect -> FAIL
Else unresolved uncertainty -> REVIEW
Else fully established match -> PASS
```

A fatal evidence-integrity failure must produce ERROR rather than a manufacturing classification based on corrupt evidence.

Do not hide confirmed defect details when other independent observations remain uncertain.

Keep `PENDING_COMPARISON` as an application lifecycle state, not a manufacturing result.

The engine must follow a conservative policy:

**Uncertainty must never silently become PASS.**

---

## 25. Defect localization metadata

Phase 5 will display red and yellow boxes on the original inspected image.

Phase 4 must generate all necessary localization metadata.

### Confirmed wrong ferrule

Use its actual inspection bounding box.

### Confirmed extra ferrule

Use its actual inspection bounding box.

### Wrong device or device ID

Use the corresponding actual inspection device or ID bounding box.

### Missing ferrule

A missing object has no actual detected bounding box.

Generate an estimated expected position only when the spatial transformation is reliable.

Possible approaches:

- Project the expected reference box through a validated geometric transform.
- Map the reference box through device-relative coordinates.
- Use a locally validated expected-position model.

Clearly label such coordinates as:

```text
projected_expected_position
```

Do not represent them as actual detected coordinates.

For future visualization, missing ferrules should use dashed red boxes rather than solid boxes.

If a reliable expected location cannot be established, return no projected box and include an explicit localization uncertainty reason.

### Ambiguous observations

Provide actual or projected bounding boxes where supported by evidence.

These will later be rendered in yellow.

Never invent a box just to make the future report look complete.

### Suggested localization schema

```json
{
  "image_role": "inspection",
  "box_px": [100, 200, 150, 300],
  "geometry_source": "observed",
  "color_role": "defect",
  "line_style": "solid",
  "issue_id": "issue-001"
}
```

For missing observations:

```json
{
  "image_role": "inspection",
  "box_px": [100, 200, 150, 300],
  "geometry_source": "projected_expected",
  "color_role": "defect",
  "line_style": "dashed",
  "issue_id": "issue-002"
}
```

Provide drawing-ready output that Phase 5 can consume without recalculating comparison decisions.

Optionally implement a small standalone OpenCV visualization helper for algorithm testing.

Do not build the actual Phase 5 review page.

---

## 26. Structured comparison output schema

Introduce a versioned comparison metadata contract:

```text
panelsight.comparison.v1
```

The result should contain:

- Comparison ID.
- Inspection ID.
- Golden Reference ID.
- Golden Reference version.
- Project ID.
- Panel ID.
- Device Class.
- Inspection attempt number.
- Overall comparison status.
- Device comparison result.
- Device ID comparison result.
- Upper ferrule comparison results.
- Lower ferrule comparison results.
- Unassigned observations.
- Confirmed defects.
- Review issues.
- Matching diagnostics.
- Alignment diagnostics.
- Localization metadata.
- Reference and inspection evidence digests.
- Algorithm version.
- Configuration version or digest.
- Processing metrics.
- Timestamp.

Illustrative result:

```json
{
  "schema_version": "panelsight.comparison.v1",
  "comparison_id": "uuid",
  "inspection_id": "uuid",
  "golden_reference_id": "uuid",
  "reference_version": 1,
  "panel_id": "PNL-001",
  "device_class": "VMR",
  "attempt_number": 1,
  "status": "FAIL",
  "device": {
    "expected": "VMR",
    "observed": "VMR",
    "status": "MATCH"
  },
  "device_id": {
    "expected": "BAR1",
    "observed": "BAR1",
    "status": "MATCH"
  },
  "upper": [
    {
      "expected_obs_id": "U01",
      "observed_obs_id": "U01",
      "expected_label": "-BAR1-L1",
      "observed_label": "-BAR1-L1",
      "status": "MATCH"
    },
    {
      "expected_obs_id": "U02",
      "observed_obs_id": "U02",
      "expected_label": "-BAR1-L2",
      "observed_label": "-BAR1-L9",
      "status": "WRONG_FERRULE_ID",
      "observed_box_px": [300, 40, 350, 180]
    }
  ],
  "lower": [],
  "defects": [],
  "review_issues": [],
  "alignment": {
    "method": "device_relative",
    "accepted": true
  },
  "summary": {
    "matched_ferrules": 1,
    "wrong_ferrules": 1,
    "missing_ferrules": 0,
    "extra_ferrules": 0,
    "review_observations": 0
  },
  "metrics": {
    "total_comparison_ms": 0
  }
}
```

This is only an illustrative contract. Actual defect records and metrics must be populated consistently from the generated result.

Use strict validation.

Ensure summary counts cannot contradict detailed records.

Avoid double-counting swapped-ferrule groups and their individual mismatches.

The output must be directly usable by Phase 5 without AI-generated report interpretation.

---

## 27. Determinism and explainability

Given identical validated inputs, images, algorithm version and configuration, the comparison engine must produce the same substantive result.

Exclude execution timestamps, unique run IDs and measured runtimes when testing deterministic equivalence.

The engine must be explainable.

For each correspondence, retain:

- Expected observation ID.
- Observed observation ID.
- Normalized spatial distance.
- Matching method.
- Relevant geometric diagnostics.
- Alternative candidates where meaningful.
- Reason for accepting or rejecting the match.
- Label comparison outcome.

A reviewer should be able to understand why a ferrule was marked:

- Correct.
- Wrong.
- Missing.
- Extra.
- Ambiguous.

Do not produce unexplained numeric confidence scores.

Do not expose internal debugging details unnecessarily in the future end-user interface, but preserve sufficient structured diagnostics for testing and engineering review.

---

## 28. Configuration and threshold management

Centralize all comparison thresholds in a typed configuration module.

Potential configuration parameters:

- Maximum horizontal matching distance.
- Maximum vertical matching distance.
- Size consistency tolerance.
- Minimum acceptable alignment inliers.
- Maximum reprojection error.
- Assignment gap penalties.
- Ambiguity margin.
- Duplicate-overlap threshold.
- Geometry consistency tolerance.
- Supported device aliases.
- Strict label-normalization policy.
- Image registration enablement.

Use dimensionless or appropriately normalized thresholds where possible.

Avoid hardcoded pixel thresholds that break when image resolution changes.

Explain how every default threshold was chosen.

Mark thresholds as provisional unless supported by representative real-world calibration.

Validate configuration ranges.

Version the configuration.

Store the actual configuration identity used for each comparison.

Do not claim that thresholds are optimized for ABB production without relevant empirical validation.

---

## 29. Panel and inspection attempt handling

The current application supports multiple inspection attempts for the same panel and Golden Reference.

Do not overwrite previous comparisons when a device is reinspected.

A comparison result must be associated with an exact Inspection record, not merely a Panel ID.

For example:

```text
Project A / PNL-001 / VMR / Attempt 1 -> FAIL
Project A / PNL-001 / VMR / Attempt 2 -> PASS
```

Both results must remain historically accessible.

Provide enough metadata for Phase 5 to select the latest applicable inspection attempt when presenting current panel status.

Do not implement the complete panel-level dashboard.

If a panel-level aggregation helper is included, clearly distinguish:

- Device-level comparison status.
- Latest inspection attempt.
- Multiple required device classes.
- Uninspected device classes.

Never classify an entire panel as PASS merely because one selected device passed.

The current MVP assumes one target device configuration per registered Device Class within a panel. Preserve this assumption and document its limitations.

---

## 30. Django integration adapter

Implement a thin integration adapter compatible with the existing Django project.

Suggested interface:

```python
from webapp.services.comparison import compare_inspection

result = compare_inspection(inspection_id)
```

The adapter should:

1. Retrieve the exact Inspection record.
2. Retrieve its linked GoldenReference.
3. Resolve stored evidence paths safely.
4. Validate reference and inspection identity.
5. Validate image and metadata integrity.
6. Load original and reviewed perception.
7. Invoke the standalone comparison engine.
8. Persist the resulting comparison.
9. Update the inspection comparison status.
10. Return the structured result.

Use actual existing storage conventions.

The current reference and inspection models may store paths relative to different roots or class directories. Verify the actual code before implementing path resolution.

Never assume that a database path is a safe absolute filesystem path.

Do not bypass existing path containment checks.

---

## 31. Comparison persistence

Design a non-destructive persistence mechanism.

Preferred approach:

Create a separate `ComparisonResult` model or equivalent immutable/versioned result record.

Suggested fields:

- UUID.
- Inspection foreign key.
- Golden Reference foreign key or derivable relationship.
- Status.
- Result JSON.
- Algorithm version.
- Configuration digest.
- Reference evidence digest.
- Inspection evidence digest.
- Comparison fingerprint.
- Result file path where applicable.
- Created timestamp.
- Processing duration.

Extend the existing `Inspection.ComparisonStatus` appropriately:

```text
PENDING_COMPARISON
PASS
FAIL
REVIEW
ERROR
```

Use the existing status field as an indexed lifecycle/current-result summary.

Keep the actual authoritative comparison report in the dedicated result record.

### Historical immutability

The existing Phase 3 inspection metadata contains:

```text
comparison_status: PENDING_COMPARISON
```

That metadata is part of the original submitted evidence.

Do not overwrite immutable original inspection JSON simply to update its comparison status.

Instead:

- Preserve original inspection evidence.
- Store the comparison result separately.
- Update the database comparison lifecycle/status field.
- Expose current status through the comparison result relationship.

Document this distinction for Codex and Phase 5.

### Idempotency

The same inspection, evidence, algorithm version and configuration should not create duplicate equivalent comparison results.

Use a deterministic comparison fingerprint or equivalent uniqueness constraint.

Allow versioned recomparison if:

- The algorithm changes.
- Configuration changes.
- A new explicitly authorized comparison revision is required.

Preserve historical results.

### Migrations

Provide proposed additive Django migrations based on the actual baseline repository.

Codex must review and reconcile them with the current local migration state.

Never create destructive migrations or require a database reset.

---

## 32. Comparison file storage

If comparison reports are exported to disk, store them within the existing inspection evidence hierarchy without modifying original metadata.

Suggested logical structure:

```text
Inspection History/
    <Project Folder>/
        <Device Class Folder>/
            Images/
                0000_golden_reference.png
                0001_PNL-001_<inspection_id>.png

            Metadata/
                0000_golden_reference.json
                0001_PNL-001_<inspection_id>.json

            Comparisons/
                <inspection_id>/
                    <comparison_fingerprint>.json
```

The exact structure may be adapted to the current repository.

Requirements:

- Preserve Golden Reference files.
- Preserve original inspection files.
- Never overwrite existing comparison evidence.
- Validate paths.
- Use safe filenames.
- Use atomic writes.
- Prevent duplicate publication.
- Handle database and file-write failures consistently.

Do not store duplicate copies of all existing source images.

---

## 33. Automatic comparison integration

Design and implement an explicit integration mechanism for running the comparison after successful inspection submission.

Recommended behavior:

```text
Associate submits inspection
        |
Immutable inspection evidence is saved successfully
        |
Comparison Engine runs locally
        |
Comparison result is persisted
        |
Inspection.comparison_status is updated
```

Comparison should run only after the inspection evidence has been committed successfully.

Do not hold a database write transaction open throughout expensive image processing.

A failed comparison must not invalidate or delete the successfully submitted inspection.

The submitted inspection must remain recoverable for retry.

Do not automatically trigger new ABBY calls.

Provide an explicit service and management command to compare or retry pending inspections.

For example:

```powershell
python manage.py compare_inspections --pending
```

Provide support for an individual inspection identifier.

Avoid unnecessary background queues, Celery or Redis.

If automatic integration requires editing existing Phase 3 submission files, include the exact minimal proposed patch in the handoff package and explain it in `implementation.md`.

Codex will apply and reconcile these changes locally.

---

## 34. Standalone CLI

Provide a standalone comparison CLI for testing without Django.

Suggested command:

```powershell
python -m comparison_engine compare `
    --reference "golden_reference.json" `
    --inspection "inspection.json" `
    --reference-image "golden_reference.png" `
    --inspection-image "inspection.png" `
    --output "comparison.json"
```

Support equivalent functionality even if your final interface differs.

Provide options for:

- Configuration file.
- Diagnostic output.
- Optional alignment.
- Optional test visualization.
- JSON output.

Use clear exit codes.

Document the distinction between:

- Successfully executed comparison resulting in FAIL.
- REVIEW outcome.
- Operational comparison failure.

A manufacturing FAIL is not a software crash.

Support offline execution without credentials.

---

## 35. Evaluation and benchmarking

Build a lightweight evaluation framework.

Evaluate the comparison engine against manually labeled or synthetic reference/inspection pairs.

Measure:

- Correct correspondence accuracy.
- Wrong-label detection precision and recall.
- Missing-ferrule precision and recall.
- Extra-ferrule precision and recall.
- Swap detection accuracy.
- Overall classification accuracy.
- False PASS rate.
- False FAIL rate.
- REVIEW rate.
- Alignment success and rejection rates.
- Average CPU comparison latency.
- Median latency.
- P95 latency where sufficient samples exist.

Treat false PASS as the most consequential error.

Also evaluate excessive false FAIL and REVIEW outcomes, since unnecessary rejection increases industrial inspection workload.

Do not optimize only overall accuracy.

Evaluate robustness under:

- Translation.
- Scale changes.
- Different crop margins.
- Small camera rotations.
- Perspective changes.
- OCR uncertainty.
- Partial visibility.
- Detection omissions.
- Duplicate detections.
- Incorrect coordinates.

Clearly distinguish synthetic performance from real-world industrial performance.

Do not invent benchmark results.

---

## 36. Mandatory automated test scenarios

Implement comprehensive tests.

### Correct configurations

1. Identical reference and inspection.
2. Identical wiring with translated coordinates.
3. Identical wiring with scaled image dimensions.
4. Different crop margins.
5. Legitimate empty upper row.
6. Legitimate empty lower row.
7. Valid manually corrected OCR.

### Incorrect configurations

8. Wrong device type.
9. Wrong device ID.
10. One wrong upper ferrule.
11. One wrong lower ferrule.
12. Multiple wrong ferrules.
13. One missing middle ferrule.
14. Missing first ferrule.
15. Missing last ferrule.
16. Multiple missing ferrules.
17. One extra middle ferrule.
18. Multiple extra ferrules.
19. Adjacent ferrule swap.
20. Non-adjacent ferrule swap.
21. Multi-position permutation.
22. Cross-row misplacement.
23. Wrong ferrule ID combined with a missing ferrule.
24. Missing and extra ferrules in the same inspection.

### Ambiguity

25. Unreadable ferrule ID.
26. Unreadable device ID.
27. Ambiguous OCR characters.
28. Duplicate detection.
29. Unassigned ferrule.
30. Occluded ferrule.
31. Partially visible upper row.
32. Partially visible lower row.
33. Row completely outside the image.
34. Missing observation with insufficient evidence of absence.
35. Ambiguous geometric assignment.
36. Invalid bounding box.
37. Unreliable alignment.
38. Multiple candidate devices.
39. Repeated legitimate labels.
40. Incomplete Golden Reference.

### Correction provenance

41. Valid manual label correction.
42. Invalid correction audit.
43. Correction that does not resolve structural uncertainty.
44. Manually edited coordinate rejection.
45. Original and reviewed metadata disagreement.
46. Corrected unreadable text retaining original uncertainty status.

### Integrity and lifecycle

47. Wrong Golden Reference ID.
48. Wrong reference version.
49. Reference metadata hash mismatch.
50. Inspection image hash mismatch.
51. Missing image file.
52. Unsupported schema.
53. Archived project historical comparison.
54. Duplicate comparison execution.
55. Multiple inspection attempts.
56. Database persistence failure.
57. File publication failure.
58. Recomparison with changed algorithm/configuration version.

### Alignment and localization

59. Valid translation transform.
60. Valid scale transform.
61. Small camera rotation.
62. Moderate perspective transformation.
63. Degenerate homography rejection.
64. Mirrored image rejection or REVIEW.
65. Missing-ferrule projected location.
66. Unreliable projected location returns no fabricated box.
67. Actual defect boxes remain within image bounds.

### Determinism and performance

68. Stable matching across repeated runs.
69. Stable tie-breaking.
70. Input ordering does not improperly change spatial correspondence.
71. No cascading false mismatches after a missing ferrule.
72. No false PASS caused by matching swapped ferrules by label.
73. No ABBY request during comparison.
74. No mutation of input metadata or images.

Add further tests where necessary.

Do not simply write tests that repeat the implementation's assumptions.

Use adversarial and boundary cases to challenge the algorithm.

---

## 37. Engineering validation

Before final delivery:

- Run the new standalone comparison test suite.
- Run compatible existing Phase 1, Phase 2 and Phase 3 offline tests in a baseline copy where feasible.
- Test the actual public comparison interface.
- Test sample application metadata.
- Test the Django adapter against the baseline repository.
- Verify that the comparison engine requires no ABBY key.
- Verify that no network calls are made.
- Verify that input images and metadata remain unchanged.
- Verify that all required modules can be imported.
- Verify package installation instructions.
- Verify serialization.
- Verify migration compatibility in a disposable test database.
- Verify the generated ZIP can be extracted successfully.

Report actual test results.

If your execution environment prevents running a test category, explicitly document which tests were not executed and why.

Do not report unexecuted tests as passed.

---

## 38. Performance requirements

The comparison engine should be lightweight enough to run locally on an ordinary laptop.

Prioritize:

- Reliable geometry.
- Correct one-to-one matching.
- Efficient NumPy operations.
- Bounded feature matching.
- Bounded image registration.
- Configurable image downscaling for registration with correct coordinate remapping.
- Minimal disk I/O.
- No external AI requests.
- No unnecessary full-image processing.

Use the simplest method that satisfies reliability requirements.

Perform image registration adaptively, not automatically for every image.

Measure actual CPU latency on your available environment.

Do not guarantee arbitrary millisecond targets without testing.

Document algorithmic complexity and practical scaling behavior for increasing ferrule counts.

---

## 39. Security and reliability

Implement:

- Safe metadata parsing.
- Strict schema validation.
- Safe image loading.
- File size and image dimension limits where relevant.
- Path traversal prevention.
- Hash validation.
- Deterministic error handling.
- No arbitrary code execution.
- No unsafe deserialization.
- No unrestricted external requests.
- No secret exposure.
- No input mutation.

Treat all metadata and image files as untrusted inputs.

Do not include confidential ABB images, credentials, `.env` files or actual local databases in the delivery ZIP.

Use synthetic fixtures and authorized repository assets only.

---

## 40. Required deliverable structure

Deliver a downloadable ZIP named:

```text
ABB_PanelSight_Phase4_Comparison_Engine.zip
```

The ZIP must contain only Phase 4 additions, required integration patches and supporting documentation.

Suggested structure:

```text
ABB_PanelSight_Phase4/
│
├── implementation.md
├── README.md
├── requirements-phase4.txt
├── manifest.json
│
├── comparison_engine/
│   ├── __init__.py
│   ├── __main__.py
│   ├── engine.py
│   ├── schemas.py
│   ├── config.py
│   ├── geometry.py
│   ├── alignment.py
│   ├── matching.py
│   ├── labels.py
│   ├── uncertainty.py
│   ├── classification.py
│   ├── localization.py
│   ├── report.py
│   └── cli.py
│
├── integration/
│   ├── webapp/
│   │   ├── services/
│   │   │   └── comparison.py
│   │   └── management/
│   │       └── commands/
│   │           └── compare_inspections.py
│   │
│   ├── patches/
│   │   ├── models.patch
│   │   ├── inspection_submission.patch
│   │   └── other_required_changes.patch
│   │
│   └── proposed_migrations/
│
├── tests/
│   └── comparison/
│
├── examples/
│   ├── reference.json
│   ├── inspection_pass.json
│   ├── inspection_fail.json
│   ├── inspection_review.json
│   └── example_comparison_results/
│
└── reports/
    ├── test_results.md
    └── benchmark_results.json
```

Adjust the exact structure based on the implemented architecture.

All files listed as implemented must actually exist.

Do not include placeholder files for mandatory functionality.

Do not include the complete original ABB PanelSight repository unless a specific file must be provided as an integration replacement.

Prefer minimal, reviewable patches over complete replacements of existing files.

---

## 41. Mandatory implementation.md — Instructions for Codex

The ZIP must contain a comprehensive file named exactly:

```text
implementation.md
```

This document is specifically intended for Codex, which has full access to my local project.

It must contain the following sections.

### A. Implementation summary

- What Phase 4 implements.
- Scope boundaries.
- Core design decisions.
- Dependencies.
- Algorithm overview.

### B. Repository baseline

- Repository URL.
- Branch.
- Exact commit SHA.
- Relevant source files analyzed.
- Existing contracts relied upon.
- Any known differences from the original specification.

### C. Complete file integration map

For every delivered file, specify:

- Path inside ZIP.
- Intended destination path in my local project.
- Whether it is a new file, patch or replacement.
- Dependencies.
- Required integration changes.

Example:

| Package file | Local destination | Operation |
|---|---|---|
| comparison_engine/engine.py | comparison_engine/engine.py | Add |
| integration/webapp/services/comparison.py | webapp/services/comparison.py | Add |
| integration/patches/models.patch | webapp/models.py | Merge changes |
| integration/proposed_migrations/... | webapp/migrations/... | Reconcile migration |

### D. Data contract integration

Explain:

- Existing Golden Reference inputs.
- Existing inspection inputs.
- Original versus reviewed perception.
- Correction audit interpretation.
- New comparison result schema.
- Database relationship.
- Comparison status lifecycle.
- Comparison fingerprints.
- Historical immutability.

### E. Exact integration steps

Provide a sequential integration procedure:

1. Inspect current local Git status.
2. Compare local repository against the baseline SHA.
3. Review the package manifest.
4. Add new standalone comparison engine files.
5. Add the integration adapter.
6. Merge required model changes.
7. Reconcile migrations.
8. Update dependencies and package discovery.
9. Merge the inspection submission hook.
10. Add management commands.
11. Verify file storage behavior.
12. Run new tests.
13. Run existing regression tests.
14. Resolve compatibility issues.
15. Perform a smoke test.
16. Confirm Phase 5 readiness.

### F. Existing files requiring modification

Specify all required changes to:

- `webapp/models.py`
- `webapp/services/inspections.py`
- `webapp/inspection_views.py`
- `pyproject.toml`
- `requirements.txt`
- `requirements-dev.txt`
- Other relevant files.

Do not assume these files should be overwritten.

For every modification, explain why the change is required.

### G. Migration instructions

Include:

- Proposed migration dependencies.
- Required new model fields or models.
- Existing data preservation.
- Handling pending historical inspections.
- Migration verification.
- Backup and rollback considerations.

No destructive database reset.

### H. Automatic comparison integration

Explain exactly:

- Where the comparison service is invoked.
- When inspection submission commits.
- How failures are handled.
- How pending comparisons are retried.
- How duplicate comparisons are prevented.
- How result persistence works.

### I. Testing instructions

Provide exact commands for:

- Installing new dependencies.
- Running standalone comparison tests.
- Running Django integration tests.
- Running full regression tests.
- Running management commands.
- Inspecting comparison output.

Use Windows-compatible examples for my local environment.

### J. Algorithm documentation

Explain:

- Coordinate normalization.
- Alignment hierarchy.
- Mathematical matching objective.
- Matching constraints.
- Gap penalties.
- Ambiguity detection.
- Missing and extra detection.
- Swap detection.
- Label matching.
- Status aggregation.
- Threshold management.

### K. Phase 5 interface

Document how the future Inspection Result and Review page should retrieve:

- Comparison status.
- Expected versus observed labels.
- Defect records.
- Review issues.
- Actual coordinates.
- Projected expected coordinates.
- Row and panel identifiers.
- Image paths.
- Latest attempt status.

Provide example Python usage.

### L. Known limitations and assumptions

Explicitly document:

- Uncalibrated thresholds.
- Unsupported device geometries.
- Missing-versus-undetected ambiguity.
- Image alignment limitations.
- Repeated-label ambiguity.
- One-device-configuration-per-class assumption.
- Real-world validation requirements.
- Any unexecuted tests.
- Any incomplete integration requirements.

### M. Codex-specific instructions

Include the following instructions explicitly:

"Codex has full access to the user's local ABB_PanelSight project. Treat the current local project as the source of truth. Inspect the supplied Phase 4 package and its baseline repository version. Integrate the implementation through minimal compatible changes rather than blindly overwriting existing files. Preserve all Phase 1–3 functionality, data, Golden References, inspections, environment configuration and local modifications. Reconcile migrations and dependencies. Run all applicable tests. Fix integration issues and direct or indirect workflow inconsistencies. Do not implement Phase 5 or later phases. Do not reset the database, create a new branch, push changes or generate another ZIP."

---

## 42. Package manifest

Create `manifest.json`.

Include:

- Module name.
- Phase.
- Package version.
- Baseline repository.
- Baseline commit SHA.
- Python compatibility.
- Required new dependencies.
- New files.
- Existing files requiring changes.
- Proposed migrations.
- Public interfaces.
- Test commands.
- Known integration requirements.

Where practical, include SHA-256 hashes of delivered files.

The manifest must help Codex verify the package contents and detect accidental omissions.

---

## 43. Definition of done

Phase 4 is complete when:

- The comparison engine is fully implemented.
- It can run independently without Django.
- It can run offline without ABBY.
- It consumes the actual existing metadata schemas.
- It validates exact Golden Reference relationships.
- It compares device types and IDs.
- It performs position-aware ferrule matching.
- Missing ferrules do not cause cascading mismatches.
- Extra ferrules do not disrupt valid correspondence.
- Swapped ferrules cannot incorrectly receive PASS through label-only matching.
- Uncertain evidence is preserved.
- Missing-versus-undetected ambiguity is handled conservatively.
- PASS, FAIL, REVIEW and ERROR classifications are deterministic.
- Comparison outputs are structured and explainable.
- Defect localization metadata is provided.
- Historical inspection evidence remains immutable.
- Django integration code is provided.
- Proposed migrations are provided.
- Standalone tests are implemented and executed where possible.
- Integration tests are implemented.
- Actual test results are documented.
- Known limitations are documented.
- `implementation.md` contains sufficient instructions for Codex.
- The downloadable ZIP contains the complete Phase 4 deliverables.

---

## 44. Final response requirements

Do not finish by giving me only source-code snippets or a conceptual explanation.

Actually create the implementation files in your own execution environment.

Execute available tests.

Package the complete deliverables into:

```text
ABB_PanelSight_Phase4_Comparison_Engine.zip
```

Provide a downloadable link to that ZIP.

The ZIP must include `implementation.md`.

Also provide a concise final summary containing:

1. Selected comparison algorithm.
2. Reason for selecting it.
3. Implemented functionality.
4. Test results.
5. Measured performance.
6. Known limitations.
7. Integration readiness.

Do not modify the remote GitHub repository.

Do not build Phase 5, Phase 6 or Phase 7.

Do not provide an entire rebuilt application.

**Primary objective: Deliver an independently developed, mathematically sound, deterministic, uncertainty-aware, reliable and explainable industrial comparison engine, fully compatible with the completed ABB PanelSight Phase 1–3 architecture and ready for Codex to merge into the existing local application.**

Prioritize correctness, low false-PASS rates, precision, recall, reproducibility, computational efficiency and maintainability over unnecessary algorithmic complexity.
:::

## Local Phase 4 integration record

### Scope and baseline

The supplied Opus package was integrated into the existing application. The archive manifest's 56 file hashes were verified after safe extraction. The local baseline was commit 9d3b6f0154f07f25b8fdf2408142339613a3c8ed. The package used 7318cd11e688a9f22ecc9b0c92a7817daf674cf0. The tracked application code matched that baseline, with the supplied ZIP added locally.

The standalone comparison_engine package remains independent of Django and the ABBY client. It consumes panelsight.perception.v1 within panelsight.golden_reference.v1 and panelsight.inspection.v1 and produces panelsight.comparison.v1. It performs CPU-only validation, alignment, correspondence, classification and localization. No additional perception request is made during comparison.

### Validation and alignment

The engine validates schema versions, identities, reference version and digests, coordinate conventions, image dimensions, and the original/reviewed perception relationship. The Django adapter also verifies the stored files against the database and checks source, crop and annotation hashes. Paths must remain inside the reference class folder. Evidence errors yield ERROR.

Boxes use half-open pixel coordinates in the orientation-corrected canonical crop. The device-relative frame uses u = (x - x0) / width and v = (y - y0) / height, with box sizes scaled by the same dimensions. Coordinates outside the device body remain valid for terminal rows.

Level 1 uses valid device boxes with consistent aspect ratios. Level 2 uses ORB feature matching and seeded RANSAC similarity estimation, with homography considered when justified. Registration is checked for inlier count, coverage, reprojection error, rotation, scale, reflection and perspective distortion. Level 3 records unavailable alignment and requires review for geometry-dependent decisions. Diagnostic scores are not calibrated probabilities.

### Correspondence and labels

Upper and lower rows are matched independently in physical left-to-right order using a monotonic dynamic programme. The cost combines horizontal displacement relative to reference pitch, vertical displacement relative to ferrule height, and size disagreement. Explicit gaps keep a missing middle position from shifting later matches. Labels are excluded from the correspondence cost, so swaps remain visible. Ambiguous candidates and inconsistent geometry are routed to review.

Device names use conservative normalization and explicitly configured aliases. Device IDs and ferrule labels are case-sensitive by default, with outer whitespace removed. Leading zeros, prefixes, separators and suffixes remain significant. OCR-confusable differences prompt review and never count as matches. Relocations and swaps are identified after spatial correspondence, including cross-row cases and repeated-label safeguards.

A missing AI detection alone cannot prove physical absence. The current perception contract provides no independent positive absence evidence, so unmatched expected positions are reported as suspected missing and require REVIEW. Extra observations can be confirmed when their evidence and spatial context are reliable; uncertain extras, duplicates and unassigned observations remain review issues. Projected expected boxes are distinguished from actual detected boxes and are supplied only when geometry permits.

### Uncertainty and classification

ERROR takes precedence for invalid or corrupt evidence and operational failures. For valid evidence, any confirmed defect yields FAIL, otherwise unresolved relevant uncertainty yields REVIEW, and only a fully established match yields PASS. Independent review issues remain in a FAIL result.

Validated text corrections can resolve text-specific uncertainty. Correction audit checks prohibit structural changes and preserve original AI output. Occlusion, partial visibility, invalid boxes, ambiguous row membership, duplicates and unreliable alignment cannot be cleared by editing text. An incomplete reference blocks a reliable PASS. The original submitted metadata and images are never rewritten.

### Persistence and workflow

Inspection submission first commits the Phase 3 evidence, then invokes comparison. A comparison failure leaves the submission intact and returns its actual comparison status. An operational failure can be retried. Repeated submissions reuse the existing inspection.

Migration 0005_comparison_results adds lifecycle statuses, a current result pointer, a short-lived comparison claim and the versioned ComparisonResult model. Processing status remains independent of comparison status. Results reference the exact inspection and Golden Reference, carry the structured JSON, status, schema/algorithm/config identity, evidence hashes, fingerprint, revision, timing and report hash, and enforce unique fingerprints and revisions per inspection.

The claim prevents concurrent publication. Image processing runs outside the database write transaction. Reports are written atomically under the class folder at Comparisons/<inspection_id>/<fingerprint>_<unique_id>.json. The database pointer and record commit together. Failed publication removes newly written files where possible and records a retryable error when the database remains available. A verified database copy can restore a missing or damaged report to a new path. Old evidence and prior results are retained.

The fingerprint covers the evidence, algorithm, configuration and options. Identical comparisons reuse the existing result. A changed configuration or algorithm creates a new revision. Explicit recomparison can create a new revision as well. Historical comparison accepts archived projects and their original references; new inspection eligibility remains unchanged.

The database backup taken before migration is data/backups/panelsight_before_phase4_20261216T075939Z_5d8fc4de.sqlite3. SQLite integrity was checked before migration. No database reset or historical backfill was performed.

### Metadata and Phase 5 interface

The comparison JSON includes identity and attempt, status and reason, device and device-ID fields, upper and lower position records, unmatched and unassigned observations, defects, review issues, errors, alignment and correspondence diagnostics, localization, evidence verification, correction audit, summary and metrics. Localization identifies actual observation boxes separately from projected expected and reference boxes, with defect/review/context roles.

The main fields of panelsight.comparison.v1 are listed below. The complete typed contract is in comparison_engine/schemas.py.

| Fields | Contents |
| --- | --- |
| comparison_id, fingerprint, revision, created_at | Result identity and revision |
| schema_version, algorithm_version, config_version, config_digest, options | Contract and configuration identity |
| inspection_id, golden_reference_id, reference_version, project_id, panel_id, device_class, attempt_number | Historical binding |
| status, status_reason, device, device_id | Classification and field comparisons |
| upper, lower, unmatched_observations, unassigned, rows | Position records and correspondence diagnostics |
| defects, review_issues, errors, localization | Issue codes and actual or projected boxes |
| alignment, reference_quality, corrections, evidence, summary, metrics | Reliability, provenance, counts and timing |

The Django service webapp.services.comparison exposes latest_comparison(inspection) and panel_overview(project, panel_id). The latter summarizes the latest attempt for each registered reference. Phase 5 can retrieve original image paths from the associated inspection and reference and use the result's localization records. No Phase 5 screens were implemented.

### Commands

~~~powershell
.\.venv\Scripts\python.exe manage.py compare_inspections --pending
.\.venv\Scripts\python.exe manage.py compare_inspections --pending --include-errors --limit 20
.\.venv\Scripts\python.exe manage.py compare_inspections --inspection <inspection-uuid>
.\.venv\Scripts\python.exe manage.py compare_inspections --inspection <inspection-uuid> --new-revision
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
~~~

The inspection option is repeatable. Pending processing and retries use existing evidence without ABBY. No migration runs a historical backfill.

### Configuration

Set PANELSIGHT_COMPARISON_CONFIG to the path of a JSON file to override validated ComparisonConfig fields. Without a file the built-in defaults apply. Unknown keys and invalid ranges are rejected. The complete configuration digest participates in the fingerprint.

Defaults include a 0.45 pitch horizontal gate, 0.75 ferrule-height vertical gate, 0.35 ambiguity margin, 0.15 device aspect log tolerance, 30 minimum feature matches, 25 minimum inliers and 0.010 relative maximum reprojection error. These thresholds are provisional and need representative industrial calibration. See comparison_engine/config.py for all fields and constraints.

### Integration changes and limitations

The adapter and migration were reconciled with the local model and storage conventions. Submission now triggers comparison after evidence publication. Integrity checks, correction validation and spatial checks were strengthened. Unspecified device counts, unverified absence, ambiguous geometry and unresolved flags are treated conservatively. Existing requirements already provide NumPy, OpenCV, Pillow and Pydantic. No dependencies were added.

The comparison engine cannot recover missed detections or establish physical absence from a missing detection. Its alignment and OCR depend on perception quality. The synthetic benchmark is not an industrial accuracy measurement. Live ABBY, physical cameras and representative production images were not exercised. Deployment requires industrial validation and threshold calibration.
