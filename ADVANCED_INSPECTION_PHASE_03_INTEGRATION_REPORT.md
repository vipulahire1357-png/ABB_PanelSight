# Advanced Inspection Phase 3 Integration Report

## Status

Phase 3 is implemented on `Optimization`, based on
`aaf90060592093a6c8cf33fee8786ab1e9d287f5`. The starting working tree was
clean and the branch matched the requested baseline. No commit or push was made.

The supplied request ends partway through section 10 at `ADAPT`. The limits
and evidence formats below use configurable defaults for the missing portion.

## Integration

The new `adaptive_verification` package wraps the existing hierarchical
inspection engine and the Phase 2 spatial engine. The primary path retains one
logical ABBY completion per valid crop. Verification defaults to disabled.
Existing v1, v2, Django and comparison entry points remain unchanged.

| Component | Implementation |
| --- | --- |
| Planning | Prioritized device identity, visibility, boundary, ferrule OCR, localization, duplicate and association checks |
| Images | Source hash checks, orientation-corrected crops, lossless PNG, bounded resizing and reversible pixel transforms |
| Inference | Batched target metadata and ROI images through the existing ABBY client |
| Budgets | Configurable target, image, payload, completion, HTTP attempt, output-token and time limits |
| Reconciliation | Per-task decisions, conflict retention, review flags and immutable source evidence |
| References | Optional Phase 2 reference validation and explicit device mapping |
| Evaluation | Offline diagnostics and observation-matched ground-truth scoring |
| Interfaces | Python orchestration, offline planning and reconciliation, opt-in live CLI |

The shared ABBY client accepts an optional per-completion HTTP attempt limit.
Its existing default behavior remains unchanged. Retries and JSON-mode fallback
consume the Phase 3 attempt budget.

The source perception and spatial records remain unchanged. Verification
evidence carries source hashes, the plan, findings, decisions, call statistics
and timings. Association and device-structure proposals remain reviewable.
Uncertain or conflicting observations retain their original evidence.

The [Phase 3 guide](Docs/ADVANCED_INSPECTION_PHASE_03.md) describes the API,
configuration, command line and evaluation format.

## Verification

Offline tests exercise the planner, ROI transforms, image identity, visibility,
physical association, duplicate checks, reference slots, budgets, retries,
malformed responses, persistence, evaluation, CLI authorization and the
complete orchestration path. The project virtual environment was used with
`PANELSIGHT_LIVE_TESTS=0`.

The full suite passed 532 tests and 8 subtests, with 3 tests skipped.

Django system checks and the migration drift check passed. A synthetic planning
benchmark is available through `python -m tests.benchmark_adaptive_verification`.
One local run planned 1, 8 and 32 device cases in approximately 0.007, 0.007
and 0.013 seconds. The default budgets selected 1, 8 and 8 targets respectively.
These timings cover synthetic planning only.

Live ABBY accuracy, gateway multi-image behavior and production quality
thresholds remain unverified. Representative, independently reviewed crops
are required for calibration and accuracy measurement.
