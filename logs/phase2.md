
# ABB PanelSight — Advanced Inspection Engine
## Phase 2: Spatial Intelligence Engine

### 1. Role and objective

Act as a principal computer vision engineer, applied mathematician, geometric algorithm specialist, industrial electrical inspection engineer and Python software architect.

Develop two interconnected modules:

1. Deterministic Spatial Association Engine
2. Hierarchical Terminal Slot Engine

Phase 1, the Hierarchical Multi-Device Perception Engine, has already been implemented and committed.

Your responsibility is to develop working, independently testable and integration-ready Phase 2 modules.

I will provide your generated ZIP to Codex, which has full access to my local repository and will integrate your implementation.

### 2. Mandatory repository analysis

Repository:

https://github.com/vipulahire1357-png/ABB_PanelSight.git

Development branch: `Optimization`

Baseline commit:

`dd77027cdda31809eca3d3565b814be3ef14c46e`

Branch URL:

https://github.com/vipulahire1357-png/ABB_PanelSight/tree/Optimization

Analyze the Optimization branch, not main.

Study at least:

- `ADVANCED_INSPECTION_PHASE_01_REPORT.md`
- `Docs/advanced_perception_v2_example.json`
- `inspection_engine/v2_schemas.py`
- `inspection_engine/v2_engine.py`
- `inspection_engine/v2_processing.py`
- `inspection_engine/v2_devices.py`
- `inspection_engine/v2_labels.py`
- `inspection_engine/v2_ferrules.py`
- `inspection_engine/v2_evaluation.py`
- `inspection_engine/v2_cli.py`
- `inspection_engine/coordinates.py`
- `inspection_engine/prompts.py`
- `inspection_engine/annotation.py`
- Existing `comparison_engine/` package
- `tests/test_advanced_perception.py`
- `tests/test_advanced_evaluation.py`
- Existing dependencies and configuration

Use the actual implementation as the source of truth.

Do not invent existing classes, modules, methods or schema fields.

If repository access is unavailable, explicitly identify the source files you need and request them. Do not proceed using an imagined repository architecture.

### 3. Existing Phase 1 architecture

Phase 1 uses one primary ABBY inference request per cropped image.

It produces the versioned contract:

`panelsight.perception.v2`

Important implemented classes:

- `PerceptionV2`
- `V2Device`
- `V2Observation`
- `BoxEvidence`
- `DeviceVisibility`
- `V2Rows`
- `V2Issue`
- `AdvancedInspectionEngine`

Important existing fields:

- `devices`
- `partial_devices`
- `unassigned`
- `device_id`
- `upper`
- `lower`
- `rows`
- `parent_device_id`
- `candidate_parent_device_id`
- `association`
- `boundary`
- `boundary_evidence`
- `visibility`
- `box_px`
- `box_ai`
- `box_valid`
- `provenance`
- `issues`
- `needs_review`

The current engine validates preliminary AI-reported associations but does not search for alternative parent devices.

Phase 2 must resolve this limitation conservatively using deterministic spatial algorithms.

The existing perception schema has strict parent-child validation. Do not violate these invariants or destructively rewrite the original observations.

### 4. Fundamental engineering principles

Follow these principles:

- AI for visual perception.
- Mathematics and geometry for spatial association.
- Golden References for expected terminal topology.
- Deterministic programming for verification.
- Humans for unresolved uncertainty.

Phase 2 must operate completely offline.

Additional ABBY API calls: zero.

Do not implement another AI inference pipeline.

### 5. Supported electrical devices

Specialize the implementation for:

1. Terminal blocks
2. Miniature Circuit Breakers (MCB)
3. Fuse holders

Support both single-device and multi-device crops.

#### Terminal blocks

A logical terminal block group can contain several individual terminal positions.

Example:

- X1: two terminal positions.
- X2: two terminal positions.
- X9: six terminal positions.

Each group must have independent upper and lower terminal associations.

#### MCB

A mechanically integrated multipole MCB is one logical device containing multiple terminal positions.

Example: FCM10.

Do not treat each integrated pole as a separate logical device.

#### Fuse holders

Each independently installed fuse holder is a separate logical device.

Example:

- F201
- F202
- F203
- F204
- F205

All sample identifiers and terminal counts are illustrative. Never hardcode them into the production algorithm.

### 6. Target architecture

```text
Phase 1: PerceptionV2
          |
          v
Device-relative geometric modeling
          |
          v
Candidate device and row generation
          |
          v
Deterministic spatial association
          |
          v
Association uncertainty assessment
          |
          v
Hierarchical terminal slot modeling
          |
          v
Structured spatial evidence
          |
          v
Future adaptive verification and comparison
```

The spatial intelligence engine must consume Phase 1 results directly.

It must not decode raw ABBY responses again or duplicate Phase 1 functionality.

## MODULE A — DETERMINISTIC SPATIAL ASSOCIATION ENGINE

### 7. Device-relative geometric modeling

For every eligible device, establish a local coordinate frame from its validated device bounding box and any additional reliable geometric evidence.

Given device bounding box:

`B = (x_min, y_min, x_max, y_max)`

Normalize an observed point `(x, y)` using:

```text
u = (x - x_min) / device_width
v = (y - y_min) / device_height
```

Preserve coordinates outside the device body because connected ferrule labels normally appear above or below it.

Generate:

- Device-relative ferrule center coordinates.
- Normalized ferrule bounding boxes.
- Horizontal projection overlap.
- Distance from upper and lower device boundaries.
- Device-relative displacement.
- Candidate row.
- Geometry reliability.

Support different crop sizes, device sizes, image resolutions and device positions.

If reliable orientation information is available, support orientation-aware transforms.

Do not invent rotation angles or perspective corrections from an axis-aligned bounding box alone.

Record the transform method and its limitations.

### 8. Device-relative inspection regions

Construct device-specific inspection regions:

- Device body region.
- Device identification label region, when evidenced.
- Upper ferrule association region.
- Lower ferrule association region.
- Boundary ambiguity zones.

Inspection regions must be adaptive to device dimensions and nearby devices.

Avoid fixed pixel thresholds.

Use normalized geometric thresholds wherever appropriate.

Adjacent device regions may overlap. Such overlap must generate competing candidates rather than silently assigning every ferrule to the nearest device.

Provide configurable thresholds for different supported device types.

### 9. Candidate association generation

Evaluate every valid ferrule against plausible device candidates.

Include:

- Original provider-observed parent.
- Candidate parent from Phase 1.
- Geometrically plausible alternative parents.
- Appropriate upper or lower row.
- Nearby device boundary conflicts.

Process all relevant observations:

- Device-specific upper ferrules.
- Device-specific lower ferrules.
- Device-specific unassigned ferrules.
- Globally unassigned ferrules.
- Observations associated with partial devices.

Partial or unreliable devices may create ambiguity, but they must not automatically become confirmed association targets.

Preserve all original observation identifiers and provenance.

### 10. Spatial scoring

Design an explainable geometric association cost.

Consider features such as:

- Horizontal overlap with the device or terminal region.
- Normalized horizontal displacement.
- Vertical distance from the expected connection side.
- Upper/lower row consistency.
- Distance from neighboring devices.
- Validity of the device boundary.
- Device visibility.
- Bounding box validity.
- Provider-reported association as supporting, not conclusive, evidence.

Design and justify the mathematical formulation.

For example:

```text
AssociationCost =
    w1 * horizontal_distance
  + w2 * boundary_distance
  + w3 * row_inconsistency
  + w4 * overlap_penalty
  + w5 * geometric_uncertainty
```

All weights and thresholds must be externally configurable and validated.

Do not express arbitrary heuristic scores as calibrated probabilities.

Expose individual cost components and rejection reasons.

### 11. Critical physical-association rule

OCR text must never determine which device physically owns a ferrule.

Consider:

- Device X1.
- Device X2.
- Ferrule labeled `-X2-1`.
- Physical position of the ferrule indicates attachment to X1.

The engine must not assign the ferrule to X2 merely because the OCR text contains X2.

Otherwise, the system will conceal the very wiring errors it is designed to detect.

Keep OCR identity and physical association completely independent.

Include explicit regression tests demonstrating this rule.

### 12. Association decision engine

Implement deterministic stages:

1. Generate candidates.
2. Apply hard geometric validity gates.
3. Calculate candidate costs.
4. Rank candidates.
5. Evaluate separation between the best and second-best candidates.
6. Evaluate consistency with available physical evidence.
7. Accept sufficiently supported associations or retain uncertainty.

The engine must support outcomes such as:

- Provider association supported.
- Geometry-supported association.
- Conflicting association.
- Ambiguous association.
- Unassigned ferrule.
- Invalid geometry.
- Insufficient evidence.

Do not force an association when multiple candidates remain plausible.

Do not implement unconditional nearest-device assignment.

Do not force one ferrule per terminal. Multiple wires or observations may legitimately belong to one terminal.

Deterministic tie handling must produce stable results without falsely resolving ambiguous physical ownership.

### 13. Physical evidence limitations

The existing PerceptionV2 contract primarily contains bounding boxes around device bodies and identification labels.

A ferrule label center is not necessarily the actual wire connection point.

Therefore:

- Do not claim electrical connectivity has been proven using bounding box proximity alone.
- Account for angled wires, displaced labels, perspective distortion and crossing wires.
- Use optional OpenCV-derived visual evidence only when reliable and explainable.
- Treat uncertain connection geometry as review-required.
- Preserve competing parent candidates.

Do not use fabricated wire endpoints or unsupported geometric extrapolation as definitive evidence.

### 14. Association output

For each ferrule, return a structured association record containing:

- Original observation ID.
- Original provider parent.
- Candidate parent devices.
- Candidate rows.
- Selected parent, if supported.
- Selected row, if supported.
- Decision status.
- Geometric cost.
- Per-feature score components.
- Candidate ranking and margin.
- Device-relative coordinates.
- Evidence and uncertainty reasons.
- Review requirement.
- Original source path.

Store association results in a separate versioned evidence structure.

Do not mutate the original PerceptionV2 result.

## MODULE B — HIERARCHICAL TERMINAL SLOT ENGINE

### 15. Objective

Build a hierarchical model of expected electrical terminal positions using reliable Golden Reference evidence.

Hierarchy:

```text
Golden Reference
  └── Logical device
       ├── Upper terminals
       │    ├── Terminal slot 01
       │    ├── Terminal slot 02
       │    └── Terminal slot N
       └── Lower terminals
            ├── Terminal slot 01
            ├── Terminal slot 02
            └── Terminal slot N
```

Terminal slots represent physical connection positions, not just the sequence of detected ferrule labels.

### 16. Golden Reference slot generation

Develop a standalone interface that consumes:

- Reference PerceptionV2 evidence.
- Phase 2 association results.
- Optional manually verified terminal geometry.
- Optional administrator-confirmed reference slot definitions.
- Optional original reference image.

Do not require Django database models inside the core algorithm.

Generate device-specific terminal slot candidates.

Each terminal slot should support:

- Stable reference-scoped slot ID.
- Parent logical device identity.
- Reference device observation ID.
- Upper or lower row.
- Spatial position relative to the device.
- Expected connection region.
- Expected ferrule observations.
- Expected ferrule count or capacity, when verified.
- Visibility state.
- Evidence source.
- Uncertainty status.
- Verification status.

Distinguish:

- Physical terminal positions verified from geometry.
- Administrator-confirmed terminal positions.
- Provisional slots derived from observed ferrule labels.

A provisional slot is not a verified physical terminal.

Do not silently treat every observed ferrule as a distinct terminal.

### 17. Device-specific terminal topology

#### Terminal block profile

Support logical groups containing variable numbers of terminal positions.

Maintain independent upper and lower associations.

Use relative spatial position, physical separators and verified terminal geometry where available.

Do not infer terminal count from the numerical suffixes of ferrule IDs.

#### MCB profile

Support single-pole and multipole electrical devices.

Preserve separate physical terminal positions inside each logical MCB.

Do not create independent devices for integrated poles.

Do not assume every upper terminal has an observable lower ferrule.

#### Fuse holder profile

Support multiple adjacent independent fuse holders.

Keep terminal slot models separate for every physical holder.

Allow different terminal configurations rather than hardcoding one upper and one lower connection for every possible fuse holder.

### 18. Stable terminal slot identities

Use stable identifiers within each versioned Golden Reference.

Illustrative identifiers:

```text
REF-D01-U01
REF-D01-U02
REF-D01-L01
REF-D01-L02
```

Distinguish:

- Observation ID: identifies a detection in one image.
- Device identification label: OCR text.
- Reference slot ID: identifies an expected physical terminal position.

These identifiers must not be interchangeable.

Do not generate persistent terminal identities from inspection-time left-to-right indexes alone.

Include reference version and integrity information so that slots cannot accidentally be matched against a different reference.

### 19. Terminal geometry modeling

Implement methods for:

- Device-relative slot center coordinates.
- Terminal connection regions.
- Normalized slot intervals.
- Adjacent terminal spacing.
- Nonuniform terminal spacing.
- Row-specific spatial ordering.
- Tolerance regions.
- Multiple ferrules associated with one terminal.
- Uncertain and overlapping terminal regions.

Where verified terminal positions exist, support projected slot regions in a different crop of the same device.

If physical terminal anchors are not available, mark the result as provisional.

Do not generate missing terminal positions merely by interpolating OCR label positions.

### 20. Terminal slot localization

Given an individual ferrule and a valid device-relative slot model, implement geometric candidate localization.

Return:

- Candidate terminal slot IDs.
- Candidate distances.
- Spatial overlap.
- Geometry reliability.
- Slot association status.
- Alternative candidates.
- Uncertainty reasons.

A missing observation must not automatically mean an empty terminal.

Phase 2 may localize candidate slots but must not determine final inspection defects.

Full reference-to-inspection matching and manufacturing decisions will be implemented later.

### 21. Reference quality assessment

Assess whether a generated terminal slot model is sufficiently reliable.

Examples of quality issues:

- Missing device label.
- Ambiguous device boundary.
- Missing geometry.
- Poor image quality.
- Uncertain ferrule ownership.
- Overlapping slot regions.
- Unverified inferred slot positions.
- Incomplete upper or lower visibility.

Use explicit structured issues.

Reference quality assessment must distinguish:

- Verified.
- Provisional.
- Needs review.
- Invalid.

Do not automatically approve a Golden Reference from successful AI extraction alone.

## COMMON IMPLEMENTATION REQUIREMENTS

### 22. Proposed package structure

Create a modular package suitable for integration into the current repository.

Suggested structure:

```text
spatial_engine/
├── __init__.py
├── schemas.py
├── config.py
├── geometry.py
├── device_regions.py
├── candidates.py
├── association.py
├── topology.py
├── terminal_slots.py
├── slot_localization.py
├── assessment.py
├── engine.py
├── annotation.py
└── evaluation.py

tests/
├── test_spatial_geometry.py
├── test_spatial_association.py
├── test_terminal_slots.py
├── test_spatial_integration.py
└── fixtures/

Docs/
└── ADVANCED_INSPECTION_PHASE_02.md

implementation.md
```

This structure is proposed, not mandatory.

Adapt it to the actual repository architecture and avoid duplicating existing utilities.

### 23. New versioned contracts

Introduce independent contracts, for example:

- `panelsight.spatial.v1`
- `panelsight.terminal_slots.v1`

Use strict Pydantic validation.

Spatial results must reference original observation IDs and preserve original evidence.

Terminal slot models must reference exact Golden Reference versions.

Expose clean, documented Python interfaces for:

- Analyzing spatial associations.
- Generating a reference terminal slot model.
- Localizing observations against slots.
- Serializing and loading spatial evidence.
- Evaluating results against verified ground truth.

These APIs must remain independent of Django and ABBY.

### 24. Technology constraints

Use:

- Python 3.11+
- NumPy
- OpenCV
- Pydantic v2
- Existing project utilities
- Pytest
- Python standard library

Prefer the existing dependency stack.

Introduce SciPy only if mathematically necessary and clearly justify its use.

Do not introduce:

- Additional AI providers.
- YOLO.
- PyTorch.
- TensorFlow.
- GPU requirements.
- Node.js.
- Agent frameworks.
- Additional ABBY inference requests.

### 25. Debug visualization

Develop optional OpenCV diagnostic overlays showing:

- Device-relative inspection regions.
- Candidate parent devices.
- Accepted associations.
- Ambiguous associations.
- Upper and lower row boundaries.
- Terminal slot regions.
- Slot IDs.
- Unassigned observations.

Use distinct visual conventions for accepted, provisional and ambiguous associations.

Do not draw invented physical wire paths.

Do not modify original image evidence.

### 26. Testing requirements

Implement comprehensive offline tests covering:

#### Spatial association

1. Single-device MCB.
2. Three adjacent terminal block groups.
3. Five adjacent fuse holders.
4. Incorrect OCR prefix with correct physical association.
5. Equal or near-equal candidate scores.
6. Incorrect provider-reported parent.
7. Globally unassigned ferrule.
8. Candidate parent from Phase 1.
9. Ferrule near adjacent device boundaries.
10. Angled or displaced ferrule observations.
11. Overlapping device regions.
12. Invalid bounding boxes.
13. Partially visible devices.
14. Hidden upper or lower rows.
15. Multiple ferrules per terminal.
16. Duplicate OCR values.
17. Deterministic repeatability.
18. Scale and translation invariance.
19. Preservation of original PerceptionV2 evidence.

#### Terminal slot modeling

1. Two-position terminal block group.
2. Six-position terminal block group.
3. Multipole MCB.
4. Independent fuse holders.
5. Unequal terminal spacing.
6. Multiple ferrules at one terminal.
7. Provisional slots without physical anchors.
8. Administrator-verified terminal definitions.
9. Ambiguous and overlapping slot regions.
10. Incomplete reference visibility.
11. Reference version mismatch.
12. Stable slot identity.
13. Schema round-trip serialization.
14. Uncertain observations that must not produce confirmed assignments.

#### Integration

- Compatibility with committed PerceptionV2 fixtures.
- No changes to original v1 functionality.
- No additional ABBY calls.
- No network dependency.
- Deterministic outputs.
- Graceful handling of malformed and incomplete evidence.
- Bounded computational complexity for dense inspection crops.

Run all available tests in your execution environment.

Clearly distinguish tests actually executed from tests that will require Codex integration.

### 27. Evaluation metrics

Provide evaluation utilities and manually verified ground-truth formats for:

- Parent-device association accuracy.
- Upper/lower row assignment accuracy.
- Terminal slot localization accuracy.
- Incorrect association acceptance rate.
- Association coverage.
- Ambiguity rate.
- False certainty rate.
- Device-relative localization error.
- Spatial processing latency.

Calculate accuracy only against verified ground truth.

Do not fabricate live performance results.

Prioritize minimizing falsely accepted associations over maximizing automatic assignment coverage.

### 28. Strict scope exclusions

Do not implement:

- Adaptive Verification Engine.
- Additional ABBY inference requests.
- OCR correction.
- Adaptive high-resolution AI inference.
- Final reference-to-inspection comparison.
- Missing ferrule confirmation.
- Wrong ferrule defect classification.
- Swapped ferrule defect classification.
- Manufacturing PASS/FAIL decisions.
- Full Django workflow migration.
- Unrelated UI changes.
- Database redesign.

These belong to subsequent development phases.

### 29. Integration compatibility

Preserve:

- `panelsight.perception.v1`
- `panelsight.perception.v2`
- Existing Golden References.
- Existing inspection records.
- Existing application behavior.
- Existing ABBY configuration.
- Existing Phase 1 APIs.

Do not destructively rewrite Phase 1 files.

If minor changes are necessary to introduce integration hooks, provide explicit patches and explain their purpose.

Prefer additive implementation.

### 30. Deliverables

Deliver a downloadable ZIP named:

`ABB_PanelSight_Advanced_Phase_02.zip`

The ZIP must contain:

1. Complete implemented Phase 2 Python modules.
2. Spatial association algorithms.
3. Device-relative geometric modeling.
4. Hierarchical terminal slot algorithms.
5. Versioned Pydantic schemas.
6. Configurable thresholds.
7. Diagnostic visualization.
8. Evaluation utilities.
9. Automated tests.
10. Synthetic test fixtures.
11. Integration documentation.
12. `implementation.md`.

The implementation document must include:

- Exact repository baseline commit.
- Files created.
- Existing files requiring changes.
- Algorithm explanations and mathematical formulations.
- Data contracts.
- Public interfaces.
- Dependency requirements.
- Integration sequence for Codex.
- Test commands and actual results.
- Expected input/output examples.
- Known limitations.
- Recommended configuration and calibration procedures.

Provide only the files necessary for Phase 2, not an entire replacement repository.

Do not include credentials, virtual environments, generated caches, confidential inspection images or unnecessary dependencies.

### 31. Execution instructions

Do not stop after proposing the architecture.

Implement, test, review and refine all requested Phase 2 functionality.

Do not modify the remote GitHub repository.

Do not push commits or create pull requests.

At the end, provide the downloadable ZIP file and a concise implementation summary.

The delivered implementation must be ready for Codex to integrate into the existing Optimization branch.

Begin development.
