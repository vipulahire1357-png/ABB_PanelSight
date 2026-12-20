# Advanced Inspection Phase 2 Integration Report

## Status

Phase 2 is integrated on the existing `Optimization` branch. The offline package,
CLI, reference model generation and explicit device-mapping localization are
available. The existing Django, v1 perception and comparison workflows remain
unchanged. No commit, push, branch switch or pull request was made.

Starting HEAD was `e647f85239874d59b5b43695b558746a8398a90d`. The working tree
was clean. Git confirmed `dd77027cdda31809eca3d3565b814be3ef14c46e` is an
ancestor of HEAD.

## Package audit

The original `ABB_PanelSight_Advanced_Phase_02.zip` remains in the project root.
It contained 34 files and had SHA-256
`427f9718adc6cbdbf97cfaa230ba7b2e11b33e77e3e030de70ad17a0646950bd`.
The archive was extracted into an isolated integration directory after checking
path containment, duplicate names, symlinks and size limits. Source, schemas,
tests, fixtures, both supplied documents and the packaging patch were reviewed.
The patch was reconciled manually with the existing package list.

## Files integrated and modified

| Location | Contents |
| --- | --- |
| `spatial_engine/` | Supplied association, geometry, region, configuration, schema, evaluation, annotation, slot, topology and CLI modules, plus bounded I/O and image binding helpers |
| `tests/` | Four supplied test modules, synthetic helpers, additional hardening tests and a timing script |
| `tests/fixtures/spatial/` | Three perception fixtures, verified truth and administrator definitions |
| `Docs/` | Phase 2 guide, regenerated configuration and evidence examples, original implementation notes |
| `ADVANCED_INSPECTION_PHASE_02_INTEGRATION_REPORT.md` | This report |

The package modules are `__init__`, `__main__`, `annotation`, `assessment`,
`association`, `candidates`, `cli`, `config`, `device_regions`, `engine`,
`evaluation`, `exceptions`, `geometry`, `images`, `io`, `schemas`,
`slot_localization`, `slot_schemas`, `terminal_slots` and `topology`.
The test modules are `test_spatial_geometry`, `test_spatial_association`,
`test_terminal_slots`, `test_spatial_integration` and `test_spatial_hardening`,
with `spatial_helpers` and `benchmark_spatial` alongside them.

Existing files modified were `pyproject.toml` and `README.md`. All existing
package registrations and runtime dependencies were retained. The historical
implementation notes are preserved in
`Docs/ADVANCED_INSPECTION_PHASE_02_SUPPLIED_IMPLEMENTATION.md`.
The original archive retains the supplied examples and patch.
The isolated `.phase2-integration/` extraction remains ignored by Git.
The command to remove this temporary directory was blocked by tool policy.

## Compatibility and corrections

- Phase 1 `PerceptionV2`, devices, observations, boxes, visibility, row states,
  issues and the advanced engine result are consumed through their actual
  contracts. Source objects are revalidated and copied. Pixel and normalized
  coordinates are checked for agreement within rounding tolerance.
- The Django adapter and existing comparison engine use v1 evidence. Their
  contracts and storage were preserved. Phase 2 exposes standalone hooks for
  a later integration.
- Spatial records now have a deterministic content digest and a complete
  record digest. Loaders and consumers validate structure and integrity.
  Reference models bind source identity, image hash, spatial digest,
  configuration and model digest.
- Uncertain provider ownership cannot supply corroboration. Geometry ranks
  independently of OCR and provider ownership. Conflicts, close competitors,
  duplicates, partial rows and ineligible devices retain uncertainty.
- Partial-row labels may form provisional slots. Administrator and reviewed
  geometry definitions retain reviewer provenance and must lie within the
  device. Overlapping definitions, including nested intervals, require review.
- Degraded reference device geometry prevents slot confirmation, including when
  its configurable cost penalty is zero.
- Rotated candidate bounds cover the full geometric gate. OpenCV line output
  is normalized across supported array shapes. Image-based measurement and
  overlays require matching image hashes.
- CLI outputs are published without overwriting existing files. JSON is bounded
  and rejects duplicate keys and non-finite numbers. Candidate evaluations,
  device and ferrule counts, image sizes and slot counts are bounded.
- The supplied Windows test guard blocked asyncio's internal loopback socket
  pair. It now permits loopback for that purpose while continuing to reject
  external socket connections and HTTP client calls.

## Architecture

```text
Cropped image
  -> AdvancedInspectionEngine
  -> one primary ABBY completion
  -> panelsight.perception.v2
  -> SpatialAssociationEngine
  -> panelsight.spatial.v1

Reference perception + spatial evidence + reviewed definitions
  -> panelsight.terminal_slots.v1

Inspection spatial evidence + reference model + verified device mapping
  -> slot localization records
```

The single primary completion applies to a valid Phase 1 live crop. Existing
bounded transport retries remain governed by Phase 1. An offline fake-client
integration test observed one primary call and zero Phase 2 calls. No live
ABBY requests were authorized or executed.

## Public interfaces and data contracts

The package exports `SpatialAssociationEngine`, `analyze_spatial`,
`save_spatial_evidence`, `load_spatial_evidence`, `verify_spatial_source`,
`generate_terminal_slot_model`, `load_terminal_slot_model`, `localize_ferrule`,
`localize_inspection`, `project_slots`, `check_reference`, `SpatialConfig`
and `load_spatial_config`.

Spatial evidence contains source identity, device frames, regions, boundary
zones, ranked candidates, geometric cost components, reasons, review status
and observation provenance. It keeps `connectivity_proven=false` and reports
zero additional AI requests. The content SHA-256 excludes timing metrics and
digest fields. The record SHA-256 covers the complete record except itself.

The reference model contains independent upper and lower rows for each logical
device. Slot identity is scoped by the reference identity and version. The
model retains observation IDs, OCR labels, reference device keys and slot IDs
as separate fields. Reference slot evidence follows administrator definitions,
reviewed physical geometry and provisional observed-ferrule clusters in that
order. Only reviewed definitions establish physical terminals. A reference
quality status never approves a reference automatically.

Localization requires an explicit one-to-one mapping supplied by a trusted
caller. The engine checks keys, device eligibility and type, configuration,
reference integrity and spatial integrity. Matching `D01` labels across crops
carry no identity meaning. Supply the independently stored full
`ReferenceIdentity` as `expected_reference` when binding to a stored reference.
SHA-256 detects corruption and mismatches. It provides no authentication against
an actor able to replace both content and hashes.

## Verification

The 88 supplied Phase 2 tests and 22 additional hardening tests passed together.
The 31 Phase 1 advanced tests passed. The complete suite finished with
498 passed, 3 skipped and 8 subtests passed in 71.59 seconds. Two skips were
the opt-in live ABBY tests. One skip required Windows symlink privileges.

| Check | Result |
| --- | --- |
| Editable package installation | Passed with declared isolated build requirements |
| Django system check | No issues |
| Migration check | No changes |
| CLI help, analyze, slots, evaluate, annotation and loaders | Passed |
| Synthetic truth evaluation | 20 matched, 20 accepted, parent and row accuracy 1.0, incorrect acceptance 0.0 |

The synthetic evaluation has no ambiguous ground-truth cases or verified slot
truth in the CLI example, so those metrics are unavailable. The test suite
separately exercises ambiguity, conflicts and verified slot localization.
The supplied Phase 1 example uses illustrative boxes that visibly differ from
the synthetic drawing despite matching source-image hashes. A separate generated
crop with matching geometry was visually reviewed for all association styles
and slot overlays. Source images were preserved.

## Performance

Five timed runs followed one warm-up per case. Timing includes perception
validation, analysis and evidence hashing. Fixture construction is excluded.
The machine used Windows 10 build 26200, Python 3.11.9, NumPy 2.4.6 and
OpenCV 5.1.0 on an Intel64 Family 6 Model 183 processor.

| Synthetic crop | Devices | Ferrules | Candidate pairs | Median | p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Three groups | 3 | 20 | 64 | 0.004972 s | 0.007418 s |
| Dense crop | 120 | 960 | 3,824 | 0.394169 s | 0.499907 s |

Reproduce with `python -m tests.benchmark_spatial --runs 5`. These measurements
describe synthetic workloads on this machine.

## Windows CLI commands

Run from the repository root. The commands below use the requested output paths
and succeed when those paths do not already exist. Choose a fresh directory
for subsequent runs.

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m spatial_engine --help
.\.venv\Scripts\python.exe -m spatial_engine analyze Docs/advanced_perception_v2_example.json --out output/spatial.json
.\.venv\Scripts\python.exe -m spatial_engine slots Docs/advanced_perception_v2_example.json output/spatial.json --reference-id TEST-REF --reference-version 1 --out output/slots.json

$run = Join-Path (Get-Location) ("output/phase2-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m spatial_engine analyze tests/fixtures/spatial/perception_three_terminal_groups.json --out (Join-Path $run "synthetic.json")
.\.venv\Scripts\python.exe -m spatial_engine evaluate tests/fixtures/spatial/truth_three_terminal_groups.json (Join-Path $run "synthetic.json")
.\.venv\Scripts\python.exe -m spatial_engine analyze Docs/advanced_perception_v2_example.json --image tests/fixtures/synthetic_device.png --annotate (Join-Path $run "overlay.png") --out (Join-Path $run "annotated.json")
.\.venv\Scripts\python.exe -c "from spatial_engine import load_spatial_evidence,load_terminal_slot_model; print(load_spatial_evidence('output/spatial.json').verify_integrity()); print(load_terminal_slot_model('output/slots.json').verify_integrity())"
```

## Limitations and Phase 3 readiness

Thresholds and device profiles are provisional. Representative, independently
verified industrial crops are required to calibrate acceptance and ambiguity
rates. Label boxes approximate connection locations. Rotation from an
axis-aligned box is approximate and perspective is unmodelled. Optional OpenCV
orientation requires bound image evidence. Hashes alone do not establish
trusted human approval. Output publication requires hard-link support.

Phase 3 can consume the versioned evidence, uncertainty reasons, source paths
and reference identities. Adaptive verification will need an explicit policy
for selecting unresolved observations, bounded request and latency budgets,
separate verification provenance and offline tests for failure propagation.
Reference-to-inspection device matching requires independent evidence.
Missing-ferrule confirmation, defect classification and manufacturing PASS/FAIL
remain outside this phase.
