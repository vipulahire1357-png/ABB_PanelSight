# ABB PanelSight architecture

## Application boundaries

- `config/` owns Django settings, URL routing and application entry points.
- `inspection/` owns Django records, authenticated views, forms, templates, admin tools, persistent workers, archive writers and session aggregation.
- `panelsight/domain/` owns the validated Golden Reference, inspection result and canonical `panelsight.observation.v1` contract.
- `panelsight/inspection/pipeline.py` owns image loading, oriented pixel coordinates, crop/ROI processing, candidate creation, provider requests, response validation, retry behavior and comparison.
- `panelsight/inspection/engine.py` is the application façade. `extract()` runs the pipeline without an expected reference. `inspect()` runs the same extraction and then compares the observations with a Golden Reference.
- `panelsight/providers/` owns the Abby, Gemini and mock vision adapters.

## Reference and inspection flows

Reference generation stores one uploaded source image and administrator-confirmed ROI before queueing the job. The worker invokes the shared engine's reference-free extraction mode. Its canonical observation document is held separately from expected values. A staff reviewer edits candidates, excludes false detections, confirms device identity and visible terminal assignments, and explicitly approves a Golden Reference revision. Raw observations, corrections, source image, crop and annotation are archived per revision.

Inspection sessions store project/panel/work-order metadata and an ordered set of approved reference requirements. Each device submission persists its source image, ROI, crop, reference snapshot, session link and idempotency key before the worker runs. The worker calls `InspectionEngine.inspect()`, which uses the same extraction path as reference generation and then evaluates observations against the frozen reference snapshot. Results, findings, annotations and provider metrics are saved in the database and project evidence archive.

The canonical observation contract carries image identity and hashes, oriented source-pixel boxes, selected ROIs, crop transforms, candidate objects, explicit association states, provider/model metadata, timings and request metrics. It does not assume coverage is complete or infer a physical connection from label proximity. Associations require explicit evidence; unknown or uncertain evidence remains for review.

## Session aggregation and exports

`inspection/sessions.py` computes the latest result for every required reference. A session passes only if all requirements have final PASS results. Fail, REVIEW, ERROR or pending work yields an attention or in-progress state. The project archive is organized as:

```text
data/projects/<safe-project-code>-<project-id>/
├── golden_references/<safe-device-id>/revision-<n>/
├── reference_drafts/<job-id>/
└── inspection_sessions/<session-id>/
    ├── session_report.json
    └── devices/<inspection-id>/
        ├── golden_reference/reference.json
        └── inspection/{inspection.json,original,cropped.png,annotated.jpg}
```

Exports are generated from these project-contained folders. The session file browser resolves requested paths beneath the computed session root and rejects traversal outside that root. ZIP export is the portable alternative to opening a server-side desktop file manager.

## Background work and startup

Local development uses `.\.venv\Scripts\python.exe manage.py runserver`. The custom runserver integration supervises the persistent worker in the serving process. Web requests validate and save work; they do not wait for provider inference. Startup checks and worker locking are implemented in the existing command. Worker failures are attached to the affected job or inspection and do not stop the Django portal.

Run migrations explicitly when deploying a schema change. SQLite database, `data/media/` and `data/projects/` are separate persistent data and should be backed up together. The active `.env` contains deployment configuration and must remain outside source control.
