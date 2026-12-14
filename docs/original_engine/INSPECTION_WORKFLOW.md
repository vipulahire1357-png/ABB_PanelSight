# Inspection workflow

1. Start the local application with `manage.py runserver`; it supervises the persistent worker. Mode and provider are shown in the header.
2. Select an approved Golden Reference (production accepts approved references only).
3. Add one or more images (validated: type, size, pixel limit, decodability; duplicates skipped).
4. Quality check: resolution, blur (Laplacian variance), glare (saturated pixels), exposure.
5. ROIs: draw manually (device, device_id, upper/lower terminal row, ferrule, suspected mismatch,
   general) or use **Auto-propose** (OpenCV heuristic) and correct.
6. Candidates: manual ferrule ROIs inside a row ROI take precedence; otherwise OpenCV proposes
   label-like boxes; optionally a first-pass vision proposal (`ENABLE_VISION_PROPOSALS=true`).
7. Tight crops per ROI (padding, boundary clamping, aspect preserved, downscale only above `MAX_LONG_SIDE`).
8. Set-of-Mark overlays with deterministic order (row reading order from the reference). Unmarked and
   marked crops are both kept. Preview shows exactly what is sent.
9. Requests: stable system prefix (A rules + B reference structure) + dynamic instruction + image.
10. Concurrent verification (default 3 in flight), retries for transient failures only.
11. Strict validation: unexpected fields, invalid/duplicate/missing marks, type errors, truncation,
    READABLE without label, labels on unreadable marks -> rejected (retried once, then ERROR).
12. Association: mark -> candidate -> ROI -> reference row/position.
13. Comparison with the Golden Reference (see `GOLDEN_REFERENCE.md`).
14. Issues with severity FAIL / REVIEW / ERROR / INFO, each with evidence.
15. Verdict: FAIL if any verified mismatch; else ERROR if technical failure/cancel; else REVIEW if any
    open item; else PASS only if every position matched with complete coverage.
16. Results tab: annotated image, tables, evidence preview.
17. Saved to SQLite and `output/inspection_<id>/`.
18. Export ZIP from Results or History.

## Verdict semantics

| Verdict | Meaning |
| --- | --- |
| PASS | All required checks matched, coverage complete, reference approved (or demo reference in demo mode). Release authorization additionally requires production mode + approved reference + real provider. |
| FAIL | At least one sufficiently verified physical mismatch. |
| REVIEW | Evidence unreadable, incomplete, contradictory, ambiguous or insufficient. |
| ERROR | Technical failure prevented complete inspection (no verified mismatch found). |
