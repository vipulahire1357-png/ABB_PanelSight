# Advanced Inspection Phase 3.5

## Status

The advanced preview and CLI produce a source-bound hierarchical summary, wiring table and OpenCV overlay. Production inspection and Golden Reference publication remain on their existing contracts. Real-image detection accuracy and Phase 4 readiness remain unverified.

## Baseline and root cause

Work began on `Optimization` at `993a584e4dd1a6756a85cedead6c0b7e3dfadc2d`. The working tree already contained a modified `panelsight-context.md`. It was preserved. No branch switch, commit, merge or push was performed.

The production `/inspect/` page uses the panel workflow. The legacy image-preparation view also remains available. Production submission routes through the relevant Django view and `webapp/services/perception.inspect_bytes`, which calls `InspectionEngine.inspect_sync`. That path returns `panelsight.perception.v1` with a singular device. The correction and storage contracts also operate on v1. This is a confirmed limitation of the production path. The screenshots alone cannot establish which engine produced every earlier result.

The protected `/validation/advanced/` page is now linked from the inspection page for eligible administrators. It reuses the upload, camera and crop components. A CSRF-protected, explicitly authorized POST creates a crop PNG and calls `run_validation`. It runs `AdaptiveInspectionEngine`, whose primary is `AdvancedInspectionEngine` and `panelsight.perception.v2`. The path continues through `analyze_spatial`, `verify_existing`, the deterministic summary, OpenCV rendering and the preview template. The CLI uses the same validation function. There is no v1 fallback in this path. Preview responses are non-cacheable and never publish production records.

## Primary detection findings

The versioned `hierarchical.v1` prompt already requests every logical device, physical grouping, independent fuse holders, visible labels, unassigned observations and uncertainty. It forbids text or connection inference. No live hierarchical provider response for the three original crops was available for scoring, so the prompt and inference settings were left unchanged.

The v2 processing path retains eligible and partial devices separately. A readable label retains a device, and an unlabeled device above the configured visibility threshold is retained. The default threshold is 0.75. Visibility estimates are uncalibrated. Duplicate warnings retain evidence. Spatial association uses geometry and provider evidence, without relying on OCR prefixes.

Primary preprocessing defaults to a 2,048-pixel long side and 4,096 output tokens. The fuse crop is 1,790 × 2,500 pixels and is resized for inference at the default setting. These are possible factors for review. The saved response and independently verified truth are needed to determine whether truncation, resizing, extraction, filtering or display caused a particular advanced miss.

## Detection optimization and remaining diagnosis

Validation records raw response availability and truncation, parsing, canonical counts, visibility filtering, duplicate warnings, spatial outcomes, verification decisions and drawable observations. With independently verified truth, one-to-one box matching reports raw and canonical matches and a possible loss stage. A missing raw box match alone does not prove a physical object was missed.

The existing offline OpenCV completeness planner suggests bounded review regions using rectangular structure, label color and supporting geometry. Suggestions remain uncalibrated and review-only. No recovery inference was added because a real advanced miss has not been established. If a pilot establishes that failure mode, evaluate original-resolution localized recovery with explicit provenance and the same additional-call budget as verification.

## Summary contract

`build_inspection_summary` accepts v2 perception, optional spatial and verification evidence, image metadata and optional `SummaryConfig`. It validates identities, geometry and existing evidence digests. `panelsight.inspection_summary.v1` retains eligible and partial devices, their body boxes, visibility, status, labels, independent upper and lower observations, unassigned observations, exclusions, issues and metrics. Each observation retains its internal ID, original OCR, supported verified OCR, effective OCR, geometry, association status and review reasons. Internal IDs never supply OCR values.

The summary digest binds the source image, perception, spatial content and full record, verification and configuration. Markdown and PNG generation check the summary digest. The image loader verifies source bytes or RGB-array identity and dimensions. Offline replay rebuilds the summary and checks it against the saved record. Source evidence remains unchanged.

## Exclusions

Configure `ignore_regions` with a name, reason, half-open crop-relative `box_px`, optional `kind`, `targets` and internal `device_ids`. The default targets are device labels and ferrules. The default exclusion and review overlap thresholds are 0.85 and 0.10. Overlap is intersection divided by the individual observation area. The largest qualifying overlap wins, with region name breaking ties.

An unassociated observation meeting the exclusion threshold can be excluded. Physically associated ferrules and labels supported by their device body remain available for review. Other overlaps above the review threshold remain visible for review. The audit records the region, reason, observation ID, overlap, rule and disposition. The same decisions drive the summary, table, overlay and evaluation view. No universal rail-strip height is assumed. Use the illustrative configuration in the README only after reviewing the actual crop.

## Annotation and output

OpenCV draws evidence-backed body, device-label and ferrule boxes using the existing box and style primitives. Blue marks devices, cyan marks readable device labels, green marks readable associated ferrules, and amber marks review observations. Callouts avoid recorded label boxes and other callouts. When space is limited, callouts move to a side margin. Long callouts wrap in the margin. OpenCV's font supports ASCII, so unsupported characters use reversible Unicode escapes. The structured record preserves the original OCR. Original image evidence is preserved.

CLI runs save `source.*`, `original.png`, `annotated.png`, perception, spatial and verification JSON, `summary_table.json`, `summary_table.md`, `exclusions.json`, `metrics.json` and findings. Parsed and redacted provider responses are included when available. Failed stages can be absent. Output directories can contain sensitive inspection data.

## API behavior

The primary path makes one logical completion per valid crop. Clear observations can require zero additional completions. The adaptive defaults allow two additional logical completions, four HTTP attempts and 3,600 total output tokens. The existing transport can retry the primary request within its own settings. Diagnostics distinguish logical calls, HTTP attempts and unknown usage. Recovery currently makes zero calls.

## Files

Created `adaptive_verification/inspection_summary.py`, `tests/test_inspection_summary.py` and `webapp/templates/webapp/_summary_ferrule.html`.

Modified `adaptive_verification/validation.py`, `adaptive_verification/validation_cli.py`, `tests/test_advanced_validation.py`, `webapp/advanced_views.py`, `webapp/inspection_views.py`, `webapp/panel_views.py`, the advanced preview and inspection templates, `README.md` and this report. The pre-existing packed context modification was left untouched.

## Automated verification

All automated runs used offline clients and `PANELSIGHT_LIVE_TESTS=0`. The phase run used a unique temporary base for each suite.

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'; $env:PANELSIGHT_LIVE_TESTS='0'
$python='.\.venv\Scripts\python.exe'
$suites=@(@{Name='Phase 1'; Files=@('tests/test_advanced_perception.py','tests/test_advanced_evaluation.py')},@{Name='Phase 2'; Files=@('tests/test_spatial_geometry.py','tests/test_spatial_association.py','tests/test_terminal_slots.py','tests/test_spatial_integration.py','tests/test_spatial_hardening.py')},@{Name='Phase 3'; Files=@('tests/test_adaptive_verification.py')},@{Name='Phase 3.5'; Files=@('tests/test_advanced_validation.py','tests/test_inspection_summary.py')},@{Name='Full regression'; Files=@('tests')})
foreach($suite in $suites) { $base=Join-Path $env:TEMP ('panelsight-tests-' + [guid]::NewGuid().ToString()); $files=$suite.Files; Write-Output ('=== ' + $suite.Name + ' ==='); & $python -m pytest -q @files --basetemp $base; Write-Output ('Exit: ' + $LASTEXITCODE) }
& $python manage.py check
& $python manage.py makemigrations --check --dry-run
```

| Suite | Passed | Failed | Skipped |
|---|---:|---:|---:|
| Phase 1 | 31 | 0 | 0 |
| Phase 2 | 110 | 0 | 0 |
| Phase 3 | 34 | 0 | 0 |
| Phase 3.5 | 28 | 0 | 0 |
| Full regression | 560 | 0 | 3 |

The full run also passed 8 subtests. Django reported no system-check issues or migration changes. An initial focused run with the default temporary directory had 26 passes, one failure and one setup error. The routing test had patched a shared base method, and the default Windows pytest directory was inaccessible. The test now patches only the legacy implementation, and the runs above use unique temporary directories.

The final regression followed the addition of Unicode callout and exclusion-truth coverage.

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'; $env:PANELSIGHT_LIVE_TESTS='0'; $python='.\.venv\Scripts\python.exe'
$base=Join-Path $env:TEMP ('panelsight-tests-' + [guid]::NewGuid().ToString())
& $python -m pytest -q tests/test_advanced_validation.py tests/test_inspection_summary.py --basetemp $base
$base=Join-Path $env:TEMP ('panelsight-tests-' + [guid]::NewGuid().ToString())
& $python -m pytest -q tests --basetemp $base
& $python manage.py check
& $python manage.py makemigrations --check --dry-run
ruff check --no-cache --select F adaptive_verification/inspection_summary.py adaptive_verification/validation.py adaptive_verification/validation_cli.py tests/test_inspection_summary.py tests/test_advanced_validation.py webapp/advanced_views.py webapp/inspection_views.py webapp/panel_views.py
```

The final Phase 3.5 run passed **30 tests** with no failures or skips. The final full run passed **562 tests**, with **3 skipped** and **8 passing subtests**. Django, migration and Ruff checks passed.

## Real-image validation

Original assets and crop coordinates are listed below. The expected counts are validation targets. They are not measured detection results.

| Source | Crop `x0 y0 x1 y1` | Expected devices |
|---|---|---:|
| `assets/n-tbF2.jpg` | `145 1300 1950 2730` | 3 |
| `assets/mcbF11.jpg` | `740 770 1365 2850` | 1 |
| `assets/fuseF11.jpg` | `170 520 1960 3020` | 5 |

Prepare crops locally without network access.

```powershell
$root = Join-Path 'output' ('phase35-' + [guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $root
$python = '.\.venv\Scripts\python.exe'
& $python -m inspection_engine.v2_cli crop --image assets/n-tbF2.jpg --box 145 1300 1950 2730 --output "$root/terminal.png"
& $python -m inspection_engine.v2_cli crop --image assets/mcbF11.jpg --box 740 770 1365 2850 --output "$root/mcb.png"
& $python -m inspection_engine.v2_cli crop --image assets/fuseF11.jpg --box 170 520 1960 3020 --output "$root/fuse.png"
```

Run the following only after authorizing transmission to ABBY.

```powershell
& $python -m adaptive_verification.validation_cli inspect --image "$root/terminal.png" --profile terminal_block --output "$root/terminal-run" --allow-live
& $python -m adaptive_verification.validation_cli inspect --image "$root/mcb.png" --profile mcb --output "$root/mcb-run" --allow-live
& $python -m adaptive_verification.validation_cli inspect --image "$root/fuse.png" --profile fuse --output "$root/fuse-run" --allow-live
& $python -m adaptive_verification.validation_cli diagnose --run "$root/terminal-run"
```

Add `--ground-truth PATH` to `inspect` or `diagnose` for independently reviewed `VerifiedTruth` JSON. Use crop-relative boxes and the exact crop filename. Evaluation reports device precision, recall, count accuracy, label exact match, ferrule precision, recall and OCR exact match, association and row accuracy. Diagnostics include unassigned and excluded observations, usage and latency. The exclusion report counts excluded ferrules matching truth at IoU 0.5. These are candidates for incorrect exclusion, including possible duplicates. The truth contract has no device-label boxes, so device-label exclusions require manual review.

Live execution was not authorized or performed. No real-image accuracy, API usage or latency measurements are claimed. The expected 3, 1 and 5 counts still require authorized testing and independent truth review.

## Limitations and Phase 4 readiness

Detection quality depends on primary inference. Review-region suggestions cannot establish missing devices. Association and visibility thresholds need representative validation. An empty row describes available evidence and cannot establish a missing ferrule. Phase 4 readiness remains conditional on the real-image gate and any justified recovery work. No comparison, defect classification or production migration was added.

## Historical cleanup audit from the baseline

The following audit describes earlier work and was not repeated in this change.

## Cleanup audit

| Candidate | Action and checks | Recovery and space |
| --- | --- | --- |
| `.phase2-integration/` | Removed 34 files after comparing every file byte-for-byte with the Phase 2 ZIP. No tracked files or reparse points were present. | Recover from the ZIP in the baseline Git commit. 293,671 bytes removed. |
| Source `__pycache__/` directories | Removed only untracked Python bytecode in the listed source and test trees. Verified file extensions and workspace boundaries. | Regenerated by Python. 5,924,463 bytes removed. |
| `.ruff_cache/` | Removed verified Ruff cache entries and cache metadata. | Regenerated by Ruff. 7,171 bytes removed in the final pass, plus its earlier cache tag. |
| Nine JSON-only `.pytest-tmp-*` directories | Removed test-prefixed, untracked test outputs after checking for unexpected files and reparse points. | Regenerable from tests. 1,418,755 bytes removed. |
| Remaining `.pytest-tmp-*` directories | Retained because they contain database files or image evidence. | No database or image files removed. |
| `ABB_PanelSight_Advanced_Phase_02.zip` | Removed after confirming the modules and tests have integrated counterparts, documentation and examples are present, and the packaging patch is superseded by the current registration. The earlier integration report records its historical presence. | Recover the exact archive from the baseline Git commit. 84,384 bytes removed. |
| `panelsight-context.md` | Retained as a tracked historical snapshot. It has no active code references, but a structural scan found credential-shaped assignments. Review it securely before sharing. No values were copied into this report. | 1,596,594 bytes retained. No credentials were changed. |
| `logs/phase2.md` | Removed as a historical prompt with no active references. The implementation report and architecture guide remain available. | Recover from the baseline Git commit. 24,762 bytes removed. |
| Supplied implementation documents and `Docs/Docs1.md` through `Docs/Docs7.md` | Retained as historical requirements and implementation evidence. The numbered documents contain substantial distinct text. | Preserved. |
| `.env`, `.venv/`, databases, backups, images, history and migrations | Preserved. Packaging metadata was retained for the local installation. | Preserved. |

The removed files total approximately 7.75 MB before filesystem overhead.
The two tracked removals can be recovered from the baseline using
`git restore --source=f3ad52b34ae56208bc8bcd165452782651997a95 --worktree -- ABB_PanelSight_Advanced_Phase_02.zip logs/phase2.md`
when recovery is needed. Eight remaining test directories contain databases and
three contain image files.

Unused imports identified by Ruff were removed from selected production modules.
The existing v1 modules and behavior remain available. Runtime and development
dependencies were retained after reviewing imports, test use and deployment
configuration. Ignore rules now cover Ruff, coverage and temporary handoff outputs.
