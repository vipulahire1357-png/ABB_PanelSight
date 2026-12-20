# Advanced Inspection Phase 3.5

## Status

The Phase 1–3 validation interface is available for an authorized pilot. Production
inspection and Golden Reference workflows remain on v1. Real ABBY accuracy remains
unmeasured because no live requests were authorized or executed.

The work was performed on `Optimization` from baseline
`f3ad52b34ae56208bc8bcd165452782651997a95`. No branch switch, commit, merge or push
was performed.

## Root cause and execution paths

The production adapter in `webapp/services/perception.py` calls
`InspectionEngine.inspect_sync` and returns `panelsight.perception.v1`.
`webapp/services/corrections.py`, stored drafts and the production result template
also operate on a single device. The supplied screenshots are consistent with that
path. They do not establish how the hierarchical model would respond.
The existing primary preprocessing limits the long side to 2,048 pixels by default
and the output budget to 4,096 tokens. The fuse crop exceeds that default image
limit. These settings warrant inspection alongside actual provider truncation
evidence during a pilot.

The validation path calls `AdaptiveInspectionEngine`, which invokes
`AdvancedInspectionEngine` for `panelsight.perception.v2`, then
`analyze_spatial` and `verify_existing`. The preview and CLI retain the complete
hierarchy, spatial evidence and verification decisions. The production adapter,
stored evidence contracts and migrations remain in place.

## Validation interface

The preview at `/validation/advanced/` is disabled by default. Set
`PANELSIGHT_ADVANCED_PREVIEW=1` in the server environment and sign in as a
superuser or an administrator of an active project. Authorization is enforced even
when the general local authentication requirement is disabled. POST requests require
CSRF protection and explicit authorization to send the selected crop to ABBY.
The page reuses the existing crop and camera components. It displays the original
crop, OpenCV overlay, every retained and partial device, independent upper and lower
observations, unassigned observations, verification decisions, usage, latency and
structured JSON. Responses are marked non-cacheable. No preview records are
published to the production database or evidence storage.

The CLI writes a new directory containing the exact input bytes, redacted primary
response, perception, spatial and verification evidence, annotation and findings.
Offline diagnosis checks the crop hash and evidence identities. Missing stages
are omitted when processing fails. Each output directory contains sensitive image
and inspection data and should be stored accordingly.

## Commands

Prepare crops from the original repository images using the commands in the
[README](README.md#phase-35-advanced-validation). Coordinates are orientation-corrected,
half-open pixel boxes. The prepared crops were checked against the original images.

The following commands require explicit authorization to send the crops to ABBY.
The README includes a unique output-directory setup.

```powershell
& $python -m adaptive_verification.validation_cli inspect --image "$root/terminal.png" --profile terminal_block --output "$root/terminal-run" --allow-live
& $python -m adaptive_verification.validation_cli inspect --image "$root/mcb.png" --profile mcb --output "$root/mcb-run" --allow-live
& $python -m adaptive_verification.validation_cli inspect --image "$root/fuse.png" --profile fuse --output "$root/fuse-run" --allow-live
```

Use `--ground-truth PATH` with independently verified v2 evaluation JSON for
accuracy. The image name must match the crop filename and boxes must use the
crop's pixel coordinates. Replay without network access using
`& $python -m adaptive_verification.validation_cli diagnose --run "$root/terminal-run"`.
The existing `inspection_engine.v2_evaluation.VerifiedTruth` contract defines the
ground-truth format.

## Original-image review

The following are manual visual readings from orientation-corrected original crops.
They are useful review notes and have not been independently verified as a scored
ground-truth dataset.

| Original | Crop box | Visual review |
| --- | --- | --- |
| `assets/n-tbF2.jpg` | 145, 1300, 1950, 2730 | X1 shows `-X1-1` and `-X1-2` on both rows. X2 shows `-X2-1` and `-X2-2` on both rows. X9 shows `-X9-1` through `-X9-6` on both rows. |
| `assets/mcbF11.jpg` | 740, 770, 1365, 2850 | One integrated FCM10 body. Upper markings read `-FCM10-1` and `-FCM10-3`. Lower markings read `-FCM10-2` and `-FCM10-4`, with adjacent repeated text visible. Physical instance counts need review. |
| `assets/fuseF11.jpg` | 170, 520, 1960, 3020 | Five bodies read F201 through F205. Upper markings read `-F201-1` through `-F205-1`. Lower markings read `-F201-2` through `-F204-2`. The F205 lower suffix needs a closer review. |

No annotated screenshot was used as inference input. The original files and saved
evidence were preserved. The screenshots demonstrate the legacy display only.

## Diagnostics and optimization

Findings record provider response availability and truncation, parsing, raw and
canonical counts, source paths, schema issues, visibility filtering, duplicate
warnings, spatial outcomes, verification decisions and drawable box counts.
With verified truth, one-to-one box matching also identifies which expected
observations have raw and canonical box evidence. The original response and
annotation remain available for review. A missing overlay box alone cannot establish
an inference miss. Browser display defects still require visual inspection.

The existing primary prompt and grouping logic were preserved. An offline
OpenCV review-region planner suggests unexplained rectangular structures with
label-like color and additional supporting geometry. Suggestions are uncalibrated,
bounded and review-only. They do not create detections or invoke ABBY.
No recovery inference was enabled because real advanced responses are unavailable
to establish a missed-detection failure mode. Once authorized pilot evidence
establishes such a failure, localized recovery can be evaluated against the same
ground truth and existing budget.

The existing adaptive verifier defaults to two additional logical completions,
four HTTP attempts and 3,600 total output tokens. The primary path makes one
logical completion, with transport retries governed by the existing client settings.
The shared deadline, client concurrency control and web admission gate remain in
use. A clean scripted case needed one primary call. Recovery currently consumes
zero calls.

## Evaluation

Real-image recall, precision, count accuracy, device-label exact match, ferrule
recall and OCR accuracy, association accuracy, false detection rate, unresolved
rate, calls and latency are **unmeasured** pending authorized inference and
independently verified truth. Scripted tests exercise contracts only. The CLI
reports the existing v2 metrics, the fraction of predicted devices unmatched to
truth as the false device detection rate, review rates, reported token usage,
HTTP attempts and elapsed processing time. Missing token values remain unknown.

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

## Verification and readiness

The new offline tests cover multi-device output, hierarchy serialization, annotation
counts, visibility filtering, unassigned observations, malformed responses, bounded
verification, candidate review regions, source integrity, authorization, CSRF and
the absence of production record publication. Existing regression tests cover
terminal grouping, independent fuse holders, multipole MCB grouping and v1 workflows.

The final full regression run passed **548 tests**, with **3 skipped** and
**8 passing subtests**. Django system checks and the migration drift check also
passed. Live tests were disabled. The baseline was 532 passed, 3 skipped and
8 passing subtests.

**Phase 4 readiness** remains conditional on authorized real-image runs and
independent truth review. Review the raw response, stage findings and overlays
before deciding whether extraction or recovery changes are warranted. No
manufacturing classification or production migration is included.
