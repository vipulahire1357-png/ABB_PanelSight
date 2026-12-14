# Architecture

```text
main.py ── ui/app.py (Tkinter) ──┐
        └─ headless / extract ───┤
                                 v
                    inspection/pipeline.py  (orchestration)
   ┌──────────────┬──────────────┼───────────────┬──────────────┬─────────────┐
imaging/       detection/     prompts/        providers/     verification/   inspection/engine.py
preprocessing  candidates     templates       base/abby/     schema.py       (deterministic decisions)
quality        (OpenCV)       (A/B/C layers)  gemini/mock    runner.py              │
roi/coords                                     capabilities  (async)                 v
set_of_mark                    caching/prompt_cache.py                    storage/db.py, reporting/exporter.py
```

## Responsibilities

| Package | Responsibility |
| --- | --- |
| `config.py` | Strict Pydantic settings from env/.env; production safety rules; secret handling |
| `domain/` | Inspection models, issue codes, Golden Reference model/normalisation/hash |
| `imaging/` | Safe loading (size/pixel/decompression limits, EXIF), quality heuristics, padded crops with `CropTransform`, Set-of-Mark rendering |
| `detection/` | OpenCV label-candidate proposals and heuristic ROI proposals; `LocalDetector` protocol for future detectors |
| `prompts/` | Versioned prompt layers (A static rules, B reference structure, C dynamic crop instruction) |
| `providers/` | Abby (HTTPX), native Gemini (google-genai), mock; error taxonomy; capabilities |
| `caching/` | Capability-aware context cache manager (SHA-256 keys, TTL, scoped invalidation, stats) |
| `verification/` | Strict observation schema + fail-closed parser; async runner (queue, semaphore, retries) |
| `inspection/` | Pipeline, comparison engine and verdicts, human review, legacy extraction |
| `storage/` | SQLite with migrations, immutability triggers, history queries, backup |
| `reporting/` | Evidence folder, annotated images, summary, metrics CSV, legacy v1 JSON, ZIP |
| `ui/` | Desktop application and zoom/pan ROI canvas |

## Key design decisions

1. **Observation vs decision split.** The vision model returns per-mark observations only (blind
   transcription; expected labels are never sent). `inspection/engine.py` makes all decisions.
2. **Fail-closed.** Any unverifiable requirement -> REVIEW; technical failure -> ERROR; FAIL survives
   technical errors; PASS requires every reference position to have a MATCH and no open checks.
3. **Physical traceability.** Every candidate has an ID, source (`opencv`/`vision`/`manual`/`roi`),
   original-image bbox, crop bbox and mark number; every check carries evidence references.
4. **Terminal identity** is verified only from legible terminal markings (`terminal_identity_basis =
   terminal_marking`). Marker order or proximity is never treated as proof of identity or connectivity.
5. **Providers are explicit.** No fallback between Abby and Gemini; Gemini additionally requires
   `ALLOW_EXTERNAL_IMAGE_PROCESSING=true`. The mock provider is labelled simulated end-to-end.
6. **Concurrency.** One shared client per run; permits are held only during provider calls.
7. **Immutability.** Automated results are immutable in SQLite (trigger) and on disk (new files only).

## Data flow per inspection

image files -> `LoadedImage` (sha256) -> `QualityReport` -> `Roi` (manual/auto) -> `Candidate` ->
`CropRecord` + `Mark` mapping -> `VisionRequest` -> `CropOutcome` (validated `ObservationResponse`) ->
`CandidateObservation` -> `CheckResult` + `Issue` -> `InspectionResult` -> SQLite + output folder.

## Future extensions (not implemented)

- Local detectors (YOLO device/terminal-row detection, ferrule segmentation) and local OCR (e.g.
  PaddleOCR) via the `detection.candidates.LocalDetector` protocol. Not bundled: no trained weights or
  validated accuracy exist for ABB panels. No adapter code is shipped to avoid presenting untested features.
- Model-based orientation estimation beyond the model-reported orientation field.
