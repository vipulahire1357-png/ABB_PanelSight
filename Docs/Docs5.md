# Phase 5 — Inspection Result and Review

## Architecture

The review workspace presents persisted Phase 4 comparison results. It does not run perception or calculate correspondence, defect classification, alignment, or projected positions. The comparison engine remains authoritative. Opening a list, report, image, attempt, or revision performs no comparison and makes no ABBY request.

`webapp/services/review.py` handles filtering, validation, summaries, and canonical evidence. `webapp/services/review_presentation.py` translates typed comparison records into table rows, issue links, and localization groups. `webapp/review_views.py` handles HTTP requests and the explicit retry. The templates and `review_workflow.js` present the data and support interactive evidence inspection.

## Results and attempt selection

The project selector lists active projects. Device classes are selected by Golden Reference UUID and validated against the selected project. Changing projects clears the class and resets pagination. Panel search uses a case-insensitive ORM substring filter and preserves leading zeros and punctuation. Status filtering applies to the validated effective status.

The default view selects the highest physical attempt number for each exact Golden Reference and Panel ID. This selection happens before status filtering. All Attempts includes each physical attempt explicitly. A newer comparison revision on an older attempt never changes which physical attempt is latest.

The database orders results before pagination, with FAIL first, REVIEW next, ERROR and PENDING_COMPARISON next, and PASS last. Each group uses descending submission time and UUID for a stable tie break. Summary counts use the same filtered set as the table. Across classes, counts represent device inspections. A selected class counts panels for that class alone. The page makes no whole-panel acceptance claim because the application has no complete required-device manifest.

Archived projects are excluded from the operational selector. Existing direct report links remain readable, preserving their evidence. Complete historical browsing is reserved for Phase 6.

## Comparison and revision policy

The selected result comes from `Inspection.current_comparison`. The loader validates its inspection and reference relationships, project and panel identity, attempt, schema, status, versions, fingerprint, evidence digests, and the serialized result hash. When a report file exists, its location and hash are checked as well. An invalid or missing selected report is shown as ERROR and cannot appear in the PASS filter. A pending inspection without a result remains PENDING_COMPARISON.

The detail page accepts a comparison UUID through `revision` and validates that it belongs to the exact inspection and reference. Opening an older revision leaves the current pointer unchanged. Attempts link to their own images and comparisons. The detail page displays up to 50 recent attempts, with All Attempts in Results providing access to earlier records.

The retry endpoint requires POST and Django CSRF protection. It calls the existing `compare_inspection` service, which owns claims, idempotency, persistence, and revision selection. It runs on stored evidence without an ABBY call. A completed equivalent comparison is reused. A busy claim is reported to the reviewer. Submitted evidence and past comparisons remain unchanged.

## Report and visualization

The report displays inspection identity, status and the engine's status reason, the exact reference and inspection crops, device fields, independent upper and lower position tables, extra and unassigned observations, confirmed defects, and attention or processing issues. Advanced diagnostics are collapsed. Missing values remain explicit.

The renderer uses Phase 4 `LocalizationItem` records. The shared `display_geometry` helper uses the same half-open pixel rectangles as the OpenCV drawing function. SVG overlays map directly to the canonical crop dimensions and preserve aspect ratios. Red indicates a confirmed defect, yellow indicates attention, and blue provides reference context. Dashed rectangles represent projected expected positions. Missing locations stay unmarked and retain their issue explanation.

Identical rectangles are grouped for display, with all linked issues retained. When a region includes both a defect and an attention finding, the all-findings view marks the red rectangle with a yellow indicator. The attention view displays the region in yellow. Selecting a finding highlights linked rows and available reference and inspection regions. The viewer supports original images, defect and attention filters, zoom, pan, reset, and enlargement. It never writes an overlay or modifies evidence. Each revision supplies its own localization data, so no overlay cache can reuse another revision.

## Integrity and errors

The viewer reuses Phase 4 reference and inspection evidence validation. It checks the canonical image against the submitted evidence and selected comparison, including dimensions. Image endpoints return only controlled reference or inspection crops. Missing or corrupt evidence produces an unavailable state. Independently valid reference evidence and report data remain available where possible. The report is marked for attention when image verification fails. List statuses reflect validated stored comparisons, while image integrity is checked when the report is opened.

All browser identifiers are validated. File paths are resolved within their expected storage folders and are never accepted from request parameters. Metadata and image decoding use the existing size limits. Django template escaping protects OCR and issue text. JavaScript uses DOM text and attributes without injecting HTML. Image responses are private and use no-store and nosniff headers.

## Performance and deployment

The list uses an indexed latest-attempt subquery, database status filtering and priority ordering, database aggregation, related-object loading, and 25-row pagination. It streams only current comparison payloads for integrity checks. Compact validated headers and report-file digests have bounded in-process caches. The first request after restart may read current report files across the selected scope. Historical payloads and full-resolution images are not loaded for the list. Detail pages validate images on demand. SVG overlays require no generated files or new dependencies.

The existing local deployment has no user authentication or role authorization. Project and relationship validation prevents accidental cross-project selection, and it does not provide access control between users. Keep the server on localhost until authentication, authorization, TLS, backups, and operational controls are in place. No `.env` changes or credentials are required for review.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/results/` | Filtered, paginated results |
| GET | `/results/<inspection-uuid>/` | Exact inspection review, with optional `revision` UUID |
| GET | `/results/<inspection-uuid>/image/<role>/` | Validated canonical crop for `reference` or `inspection`, with optional `revision` UUID |
| POST | `/results/<inspection-uuid>/retry-comparison/` | Explicit comparison retry |

Results navigation preserves project, reference, panel search, status, attempt view, and page. Invalid project/reference combinations return a validation error. Invalid revisions return 404. Unavailable canonical evidence returns 409. The retry route rejects GET and requires CSRF.

## Verification

Run from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest -q tests/test_inspection_review.py --basetemp .pytest-tmp-phase5-review
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest-tmp-phase5-final
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/results/`. Offline tests use synthetic evidence. Browser checks covered the results list, a failed report, location highlighting, original mode, and enlargement. Physical camera operation, live ABBY extraction, real industrial image quality, and site acceptance still require authorized manual validation.

## Limitations

The engine's provisional comparison policy and image quality determine the available findings. Suspected missing detections may require review because detection absence alone cannot establish physical absence. Project-wide panel acceptance requires a future complete device manifest. Phase 5 provides no human disposition workflow or complete history interface. Large project scopes may incur a cold integrity-scan cost. No migrations or additional runtime dependencies are required for this phase.
