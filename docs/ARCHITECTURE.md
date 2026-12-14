# PanelSight architecture

## Django portal

- `config/` owns Django settings, URL routing, WSGI and ASGI entry points.
- `inspection/` owns project/device/reference/inspection records, authenticated views, templates, static assets, admin registration and management commands.
- `data/panelsight.sqlite3` is the authoritative web record database. Uploaded originals and annotated images live under `data/media`; generated inspection archives are evidence snapshots and downloads.
- `inspection.apps.InspectionConfig` has no startup hooks. Importing Django settings, views, admin or WSGI does not construct a vision provider or call an external API.

## Inference flow

1. A Django request validates and stores source images and metadata, then persists a `QUEUED` reference-generation or inspection job.
2. Local `manage.py runserver` supervises `manage.py run_panelsight_worker` in a child process. The worker claims jobs from SQLite and updates durable status fields. Its single-instance process lock lets it safely requeue work left `RUNNING` by an interrupted worker when it starts.
3. Reference generation invokes the existing `InspectionPipeline` with blind extraction context. Its observations remain separate from approved expectations until staff review and approval.
4. Inspection loads the approved reference snapshot and runs the same pipeline, which owns image preparation, ROI/candidate proposals, crops, Set-of-Mark, provider requests, strict validation, comparison and result metrics.
5. Django records the verdict and findings; the worker writes an archive snapshot. The database remains the queryable source for portal pages.

The provider layer in `panelsight/providers/` shares the Abby and native Gemini adapters. `VISION_PROVIDER=auto` selects configured Abby first. Gemini fallback is transient-only and requires explicit environment/data approval. Demo simulation is visibly labeled and does not call external providers.

## Setup and operations

Use the single local startup command in the root README. Production runs a WSGI server and separately supervises the worker; Django development static-file serving is for local use, while production uses `collectstatic` and an HTTPS reverse proxy.

The named Workforce360 repository could not be fetched through the available source browser. This app uses conventional Django app/config separation and keeps its existing Python pipeline; Workforce360-specific business logic was not copied.
