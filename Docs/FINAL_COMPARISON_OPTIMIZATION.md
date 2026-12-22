# Final comparison and inspection results

Implementation report for the Optimization branch. This work is intended for a controlled shadow pilot. Formal factory quality release remains with the authorized process.

## 1. Repository findings

The single-device and hierarchical comparators used overlapping decision logic and different versions of the same classifications. The hierarchical type mismatch could be reduced to ambiguity even when both device types were reliable. Some confirmed findings were collapsed into generic codes. Historical review classifications also leaked into presentation and aggregation. Empty detections, incomplete reports and stale revisions require explicit handling to prevent an incorrect match.

The existing spatial correspondence, terminal models, signed wiring evidence, bounded verification, Django persistence and access controls provide the foundations for the changes. The active application continues to use ABBY for perception and Python for comparison.

## 2. Previous and current architecture

| Area | Previous | Current |
| --- | --- | --- |
| Verdicts | Separate review and incomplete paths mixed with quality results | MATCH and DEFECT are the completed quality verdicts. Processing, retry, recapture and incomplete remain operational states. |
| Classification | Several distinct defects could be collapsed or downgraded | Shared canonical defect codes, with reliability requirements for each finding. |
| Aggregation | Multiple status rules, with historical attempts at risk of inclusion | Shared panel policy, scoped to the current batch or latest legacy attempts. |
| Evidence | Warnings could influence verdict presentation | Diagnostics retained internally. Positive evidence and integrity checks still determine publication. |
| Results | Reference-level presentation and review-oriented controls | Device-level rows, confirmed defects first, focused evidence navigation. |

## 3. Files changed

The complete file inventory appears at the end of this report. No database migration, stored evidence, historical report, authentication mechanism or unrelated page was replaced.

## 4. Comparison policy

- PASS and FAIL remain compatible storage values. They are presented as MATCH and DEFECT.
- A confirmed defect propagates to its parent. All required applicable checks must pass for MATCH.
- Invalid evidence or a processing failure cannot publish MATCH. A verified defect takes precedence over unresolved observations when the comparison itself is valid.
- Geometry establishes correspondence before labels are compared. Ambiguous OCR values remain distinct. Original OCR is retained.
- Missing objects require positive absence evidence. Missing detections alone produce incomplete evidence. Empty rows require approved reference emptiness and positive inspection coverage.
- Swaps suppress redundant wrong-ID findings for the same exchange. Independent defects remain individually identifiable.
- Wrong terminal position requires a different verified physical terminal. Sleeve movement or bounding-box variation alone is insufficient.
- The shared policy is in inspection_engine/quality_policy.py. Versioned contracts enforce the published taxonomy.

## 5. Canonical defects

Each category is supported by the current hierarchical comparison, report contract, persistence and presentation. The active single-device workflow can use the same hierarchical comparator for a single-device crop. The legacy single-device contract also accepts the taxonomy, with evidence limitations described in section 13.

| Code | Required evidence |
| --- | --- |
| WRONG_DEVICE_TYPE | Reliable identification of a different supported device type at the geometrically corresponding device |
| WRONG_DEVICE_LABEL | Reliably readable label differs from the reference |
| SWAPPED_DEVICE_LABELS | Two geometrically corresponding devices have exchanged unique labels |
| MISSING_DEVICE_LABEL | Positive evidence that the expected label is absent |
| MISSING_DEVICE | Verified absence of the expected device |
| EXTRA_DEVICE | Distinct reliably observed device in a verified region |
| WRONG_FERRULE_ID | Reliable ID differs at the corresponding terminal |
| SWAPPED_FERRULES | Two unique ferrules are reliably exchanged |
| FERRULE_WRONG_DEVICE | Reliable association to another device |
| FERRULE_WRONG_ROW | Reliable association to the opposite row |
| WRONG_TERMINAL_POSITION | A different verified physical terminal is uniquely established |
| MISSING_FERRULE | Positive absence evidence for an expected ferrule |
| EXTRA_FERRULE | Distinct reliable ferrule outside approved positions |

Parameterized tests exercise a clean case and a confirmed defect case for every code, with repeatability checks. Absence tests use a bounded test verification client.

## 6. Retired review classifications

The following classifications are retired from new operator verdicts, filters and review queues. Diagnostic observations and historical schemas remain readable where needed. Unresolved required evidence leads to an operational state and never automatically becomes MATCH.

| Historical classification | Current handling |
| --- | --- |
| UNREADABLE_DEVICE_LABEL | Automatic verification or incomplete evidence |
| UNREADABLE_FERRULE_ID | Automatic verification or incomplete evidence |
| OCR_CONFUSABLE | Preserve distinct characters and verify required OCR |
| AMBIGUOUS_DEVICE_MAPPING | Resolve geometrically or remain incomplete |
| AMBIGUOUS_DEVICE_TYPE | Verify device identification or remain incomplete |
| UNCERTAIN_FERRULE_ASSOCIATION | Resolve association or remain incomplete |
| UNCERTAIN_LABEL_ASSOCIATION | Resolve association or remain incomplete |
| UNCERTAIN_FERRULE_LOCALIZATION | Retain diagnostic geometry |
| PARTIAL_VISIBILITY | Require sufficient coverage or recapture |
| OCCLUSION | Require sufficient evidence or recapture |
| UNRELIABLE_ALIGNMENT | Retain diagnostics and require reliable correspondence |
| SUSPECTED_MISSING_FERRULE | Require verified absence for MISSING_FERRULE |
| SUSPECTED_MISSING_DEVICE | Require verified absence for MISSING_DEVICE |
| SUSPECTED_MISSING_DEVICE_LABEL | Require positive absence for MISSING_DEVICE_LABEL |
| SUSPECTED_EXTRA_FERRULE | Require a distinct reliable extra ferrule |
| SUSPECTED_EXTRA_DEVICE | Require a distinct reliable extra device |
| SUSPECTED_FERRULE_DEVIATION | Require a confirmed canonical discrepancy |
| SUSPECTED_LABEL_DEVIATION | Require a reliable readable label discrepancy |
| DUPLICATE_DETECTION | Deduplicate or retain unresolved evidence |
| DUPLICATE_DEVICE_LABEL | Use geometry and preserve unresolved evidence |
| DUPLICATE_FERRULE_ID | Resolve identity and correspondence before classification |
| CONFLICTING_VERIFICATION_EVIDENCE | Retain conflict and prevent unsupported MATCH |
| INCOMPLETE_INSPECTION_COVERAGE | Require coverage of the applicable scope |
| UNVERIFIED_SLOT_POSITIONS | Retain provisional geometry |
| REFERENCE_INCOMPLETE | Require a valid approved reference |
| IMAGE_QUALITY_WARNING | Mild observations remain diagnostic, severe quality requires recapture |
| EVIDENCE_NOT_VERIFIED | Require valid bound evidence |

The former manual absence endpoint returns HTTP 410. Authorized Golden Reference approval and administrative access controls remain in place.

## 7. Inspection Results

The results page retains project, panel and optional device filters. Its compact summary shows the panel verdict and device and defect counts. Device rows display the name, ID, defect count, result and View action, with defects first.

The detail page focuses the selected device, shows reference and inspection crops side by side, supports zoom and verified original source viewing, and uses coordinate-based evidence overlays. Confirmed findings link to available evidence. Upper and lower rows show expected and observed values. Operational states and unresolved perception annotations use neutral presentation. Historical revisions and supporting metadata remain accessible.

The [Anomalib metrics guide](https://anomalib.readthedocs.io/en/latest/markdown/guides/how_to/evaluation/metrics.html) informed the separate evaluation of detection and localization quality. [FiftyOne detection evaluation](https://docs.voxel51.com/user_guide/evaluation/detections.html) informed matching predictions to independently labelled objects. [CVAT quality control](https://docs.cvat.ai/docs/qa-analytics/auto-qa/) informed the use of reference evidence for checking annotations. PanelSight retains its own geometry, interfaces and validation code.

## 8. Database and schemas

New comparisons use single-device v3 and hierarchical v4 contracts and their corresponding algorithm versions. The existing database fields retain PASS and FAIL storage compatibility. Older reports remain readable and are marked for recomparison when their policy is stale. Recomparison creates a revision from valid stored evidence. Historical records and hashes remain unchanged.

There is no new migration. Django system checks and the migration drift check passed. Existing transactions, duplicate protection, permissions and evidence access controls remain in use.

## 9. Workflow

1. Validate and prepare the uploaded image and crop.
2. Measure image quality before ABBY where possible. Blur below 20, darkness above 60% or clipping above 50% requests recapture.
3. Run ABBY perception and OCR, validate observations, and reuse evidence-bound outputs when available.
4. Establish geometric device correspondence and normalize OCR and device-relative coordinates.
5. Compare labels and upper and lower wiring rows using approved terminal geometry. Perform bounded automatic verification for unresolved required OCR. For geometrically matched hierarchical observations, verify confusable identifiers against the original crop. Explicit adaptive configuration can disable or limit verification.
6. Classify and deduplicate confirmed defects, aggregate the required current scope, and persist a versioned result.
7. Render the result and evidence. Missing, invalid or incomplete reports cannot establish a panel MATCH.

## 10. Test execution

The full suite passed with 823 tests, 3 skipped and 8 subtests in 152.46 seconds. Two live ABBY tests were opt-in and one symlink test required unavailable local privileges. Django system checks, migration drift checks, JavaScript syntax checks and `git diff --check` passed.

The suite includes defect, positive-match, image-quality, evidence-integrity, historical compatibility, workflow, concurrency, permissions, result filtering and device navigation tests. The pilot evaluator has tests for missing and corrupted reports. Django system checks and migration drift checks passed. Windows tests used a fresh writable basetemp directory.

## 11. Measured performance

The following measurements compare the original HEAD with the optimized worktree using the same synthetic signed cases. Each measurement used 20 runs after two warmups. Times are milliseconds for offline comparison only. ABBY, image capture, database and network time are excluded.

| Devices | Case | Original mean | Optimized mean | Original p95 | Optimized p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | Match | 22.651 | 21.149 | 24.449 | 23.161 |
| 1 | Wrong label | 23.124 | 21.332 | 24.289 | 22.770 |
| 5 | Match | 48.172 | 47.057 | 60.423 | 59.481 |
| 5 | Wrong label | 49.727 | 50.152 | 60.807 | 61.766 |

All runs produced the expected outcome. The small differences include machine variability. The five-device wrong-label case was slightly slower. These measurements establish no end-to-end or inference speedup.

## 12. Remaining pilot qualification

Run a controlled shadow pilot with independently established labels, representative panel types, lighting, camera angles, scale, occlusion and known faults. Include normal panels, every defect category and difficult negatives. Preserve the physical attempt, report hash, capture conditions and independent ground truth. Record failed, incomplete and recaptured cases in the denominator.

The ten tracked example photographs passed the severe quality gate. Independently verified defect labels and live ABBY credentials were unavailable in this worktree. Real precision, recall, false MATCH and DEFECT rates, detection coverage, OCR accuracy, ABBY call counts, inspection latency and panel time remain unqualified.

The pilot evaluator accepts a restricted manifest with version panelsight.pilot.v1 and a cases list. Each case needs an id, expected_status of PASS or FAIL, and expected_defects as canonical codes. Include a report path relative to the manifest and report_sha256 for a published comparison. Omit the report for failed attempts. Optional per-case fields include action, devices_expected, devices_detected, ferrules_expected, ferrules_detected, ocr_total, ocr_correct, abby_calls, comparison_ms and panel_ms. Record panel time once per panel. Counts for detected objects must be matched to independent ground truth.

For qualification, include expected_findings for every case, using independently annotated device and terminal locations. Each entry contains code, device_key, row and optional slot_ids and observed_ids. The device key and slot IDs refer to the approved reference. For an extra device, use observed: followed by the inspection device observation ID. For an extra ferrule without a slot, include the independently mapped observation IDs. An empty list represents a clean case. Legacy single-device findings use a null device key and position:N slot IDs. The evaluator checks that the codes agree with expected_defects.

When every case has localized labels, the evaluator matches device, row and slots and reports device_row_slots. Otherwise it reports case_code_count, which can count a wrong-location prediction as correct within the same case. Use localized labels for qualification.

The evaluator reports per-code precision and recall, false MATCH and DEFECT rates, failure and incomplete rates, actions, coverage, OCR accuracy, call counts and mean and p95 latency. Missing optional measurements remain unavailable. P95 requires at least 20 samples. Compare both implementations on the same independently labelled cases. Set acceptance thresholds with the factory quality team before release and retain authorized factory quality approval throughout the pilot.

## 13. Known limitations

- No live ABBY inference or independently labelled production evaluation was possible in this worktree.
- Legacy single-device evidence may lack independent type or cross-device observations. Such evidence cannot establish every category. Reprocess valid source evidence through the hierarchical workflow where appropriate.
- Terminal tolerances and automatic absence verification require calibration on representative factory images. Automatic absence verification remains subject to the existing configuration.
- Browser visual acceptance and factory operator usability still require a representative device and screen review.

## 14. Run and test

Use the existing Python environment and ABBY configuration. If setting up a new environment, follow the repository dependency instructions and copy the environment example only if a local configuration does not already exist. Set ABBY_API_KEY securely, retain TLS verification and never commit the environment file. Do not reset the database.

    .\.venv\Scripts\python.exe manage.py check
    .\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
    .\.venv\Scripts\python.exe manage.py migrate
    .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000

To resume durable panel jobs in a separate terminal when needed

    .\.venv\Scripts\python.exe manage.py process_panel_queue --watch

For tests, choose a new writable temporary directory on Windows

    .\.venv\Scripts\python.exe -m pytest -q --basetemp C:\path\to\new-test-temp
    .\.venv\Scripts\python.exe -m validation.benchmark_final_policy --runs 20
    .\.venv\Scripts\python.exe -m validation.pilot_report --manifest C:\restricted-pilot\manifest.json

Back up the existing database and evidence before running migrations or pilot jobs against a deployed instance. Keep pilot exports and images access controlled.

## File inventory

### Modified (65)

- `adaptive_verification/absence.py`
- `adaptive_verification/planner.py`
- `comparison_engine/decision.py`
- `comparison_engine/engine.py`
- `comparison_engine/evaluation.py`
- `comparison_engine/schemas.py`
- `hierarchical_comparison/__init__.py`
- `hierarchical_comparison/comparison.py`
- `hierarchical_comparison/engine.py`
- `hierarchical_comparison/engine_v2.py`
- `hierarchical_comparison/findings.py`
- `hierarchical_comparison/schemas.py`
- `hierarchical_comparison/schemas_v2.py`
- `hierarchical_comparison/wiring.py`
- `inspection_engine/annotation.py`
- `inspection_engine/engine.py`
- `inspection_engine/exceptions.py`
- `inspection_engine/issue_policy.py`
- `inspection_engine/v2_engine.py`
- `tests/comparison/test_cli_and_evaluation.py`
- `tests/comparison/test_comparison_engine.py`
- `tests/comparison/test_comparison_integration.py`
- `tests/hierarchical_comparison/test_hc_scenarios.py`
- `tests/phase5/helpers.py`
- `tests/phase5/test_issue_policy.py`
- `tests/phase5/test_p5_defects.py`
- `tests/phase5/test_p5_integrity_absence.py`
- `tests/phase5/test_p5_positive_match.py`
- `tests/phase5/test_two_class_contract.py`
- `tests/test_adaptive_verification.py`
- `tests/test_annotation.py`
- `tests/test_hierarchical_labels.py`
- `tests/test_hierarchical_reference.py`
- `tests/test_inspection_review.py`
- `tests/test_panel_workflow.py`
- `tests/test_phase4_workflow.py`
- `tests/test_phase5_workflow.py`
- `validation/comparison.py`
- `webapp/inspection_views.py`
- `webapp/review_views.py`
- `webapp/services/comparison.py`
- `webapp/services/comparison_policy.py`
- `webapp/services/inspections.py`
- `webapp/services/panel_output.py`
- `webapp/services/panels.py`
- `webapp/services/perception.py`
- `webapp/services/phase5.py`
- `webapp/services/reporting.py`
- `webapp/services/review.py`
- `webapp/services/review_presentation.py`
- `webapp/static/webapp/css/app.css`
- `webapp/templates/webapp/_hierarchical_slots.html`
- `webapp/templates/webapp/_hierarchy_device.html`
- `webapp/templates/webapp/_hierarchy_devices.html`
- `webapp/templates/webapp/_panel_queue.html`
- `webapp/templates/webapp/_review_issues.html`
- `webapp/templates/webapp/_review_table.html`
- `webapp/templates/webapp/_review_viewer.html`
- `webapp/templates/webapp/_wiring_rows.html`
- `webapp/templates/webapp/image_preparation_inspect.html`
- `webapp/templates/webapp/inspection_results.html`
- `webapp/templates/webapp/inspection_review.html`
- `webapp/templates/webapp/inspection_setup.html`
- `webapp/templates/webapp/panel_inspect.html`
- `webapp/urls.py`

### Created (9)

- `Docs/FINAL_COMPARISON_OPTIMIZATION.md`
- `comparison_engine/schemas_v3.py`
- `hierarchical_comparison/schemas_v4.py`
- `inspection_engine/quality_policy.py`
- `tests/phase5/test_final_quality_policy.py`
- `tests/phase5/test_pilot_report.py`
- `validation/benchmark_final_policy.py`
- `validation/pilot_report.py`
- `webapp/services/panel_results.py`

### Removed (1)

- `webapp/services/absence_review.py`
