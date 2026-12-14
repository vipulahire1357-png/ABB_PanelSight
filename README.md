# ABB PanelSight

ABB PanelSight is a Django application for visual inspection of electrical control panels. It compares inspection images with reviewed Golden References, records findings and evidence, and keeps inspection work available for later review.

The web application stores projects, references, inspections and job state in SQLite. Image analysis uses the shared PanelSight pipeline for image preparation, region-of-interest processing, Set-of-Mark overlays, provider requests, structured response validation and deterministic comparison. Reference generation and inspections are submitted as persistent jobs and processed outside the HTTP request.

> **Quality note:** PanelSight supports engineering and quality review. An image inspection does not replace required electrical testing, plant procedures or an authorized release decision. Validate the application, provider contract and inspection results with approved data before production use.

## Contents

- [Features](#features)
- [Technology](#technology)
- [Requirements](#requirements)
- [First-time setup](#first-time-setup)
- [Run the application](#run-the-application)
- [Application workflow](#application-workflow)
- [AI provider configuration](#ai-provider-configuration)
- [Data, evidence and backups](#data-evidence-and-backups)
- [Testing and verification](#testing-and-verification)
- [Production deployment](#production-deployment)
- [Project layout](#project-layout)
- [Troubleshooting](#troubleshooting)

## Features

- Authenticated Django portal for project setup, reference management, image inspection, results and history.
- Golden Reference drafts extracted from a staff-confirmed device crop without using a placeholder or expected reference; staff review, correction, explicit approval and immutable revision history.
- Persistent reference-generation and inspection jobs. Requests save work and return without waiting for AI inference.
- One local development startup command. Django supervises the background worker when `runserver` starts in debug mode.
- A shared image pipeline with ROI preparation, image-quality checks, Set-of-Mark overlays, structured provider output and deterministic reference comparison.
- Findings with evidence boxes, review history, image annotations, JSON evidence and ZIP exports.
- Project-first inspection sessions with required device progress, aggregate status, a browser evidence explorer and complete session ZIP/JSON reports.
- Abby-first provider selection and a separately configured, authorization-gated Gemini fallback.
- Local demonstration and automated tests that can use the mock provider without making external API calls.

## Technology

| Area | Components |
| --- | --- |
| Web application | Python 3.11, Django 5.2, Django templates and static files |
| Data | SQLite, Django ORM and JSON fields |
| Image processing | Pillow, OpenCV, NumPy |
| Pipeline and validation | Pydantic, HTTPX, asyncio |
| Vision providers | Abby API; Google Gen AI SDK for approved Gemini use |
| Local production WSGI option | Waitress |
| Tests | pytest, pytest-django; Tkinter GUI smoke test runs separately |

Runtime dependencies are listed in [requirements.txt](requirements.txt). Test-only dependencies are listed in [requirements-dev.txt](requirements-dev.txt).

## Requirements

- Windows 10 or 11 with PowerShell for the documented local workflow.
- Python 3.11. A working Python base installation is required by the existing `.venv`.
- Network access only when using a live inference provider. The Django portal itself does not call providers during startup.
- Abby credentials and model access for live Abby inference. Gemini credentials, model configuration and data-processing approval are required only if Gemini is selected or authorized as fallback.

## First-time setup

Run commands from the project directory in PowerShell.

### Create the environment and install runtime dependencies

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Copy the example configuration only when `.env` does not already exist. This preserves any existing provider keys and settings:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Open `.env` and configure the local application and provider settings. For local setup, the example defaults to `APP_MODE=demo` and `VISION_PROVIDER=auto`; the application can be started before any provider credentials are available.

### Prepare the database

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py migrate
```

Create a Django administrator only for a fresh installation that does not already have one:

```powershell
.\.venv\Scripts\python.exe manage.py createsuperuser
```

Do not recreate an existing virtual environment or reset migrations to fix setup problems. If `.venv` reports `No Python at ...`, inspect `.venv\pyvenv.cfg` and restore its referenced Python installation. Use `py -3.11 -m venv .venv` only when intentionally creating a new installation.

## Run the application

Everyday local startup uses this single command:

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Django's development server listens on loopback by default.

In local debug mode, the custom Django `runserver` command starts the persistent worker using the same Python interpreter and project settings. The worker processes both Golden Reference generation jobs and inspection jobs. No second terminal or worker command is needed during normal local use.

The startup lifecycle is designed to:

1. Run Django's system checks before starting the worker.
2. Start a worker only in the serving process when Django's autoreloader is enabled.
3. Use a worker process lock and conditional database updates to prevent duplicate workers and job claims.
4. Recover jobs left in a running state when the worker restarts.
5. Report worker startup failures and unexpected exits in the server terminal.
6. Stop the worker when the server exits. On Windows, a Job Object ties the worker lifetime to its server process; Ctrl+C initiates graceful cleanup.

Worker startup is limited to local debug `runserver`. It is not triggered by application imports, migrations, tests or a standalone `manage.py check`. If a code change requires a migration, apply it as a separate maintenance step before starting the server.

## Application workflow

1. **Create a project.** Enter a project code, name and optional panel ID. Project administration requires a staff account.
2. **Prepare a reference draft.** Select a project and device class, upload one JPEG, PNG or WEBP image, then draw and confirm a crop around the device. The request stores the image and crop; extraction runs only in the worker and does not compare against a Golden Reference.
3. **Review and approve.** A staff reviewer corrects candidate text, confirms visible terminal assignments, excludes false detections and confirms the device ID. Approval requires unique confirmed ferrule-to-terminal assignments. The app stores original and corrected observations, source/crop/annotation evidence and an immutable reference revision.
4. **Start an inspection session.** Select a project and all approved device references required for the panel, then enter panel and work-order IDs. The active session keeps these requirements together.
5. **Inspect required devices.** Upload or capture a device image, draw and confirm its ROI, choose a required reference and submit. The worker applies the same canonical extraction engine used for reference drafts, then performs the deterministic comparison. Use **Inspect next device** to continue the session.
6. **Review device and session results.** Review annotated evidence, findings and any human disposition. The session summary reports device completion and aggregate PASS/REVIEW status; any incomplete, failed, uncertain or errored required check prevents an aggregate pass.
7. **Browse and export evidence.** History groups session records and device inspections. Each session offers a browser file explorer, JSON report and ZIP containing the session report and device-level archives.

### Job and verdict states

Reference-generation jobs use `QUEUED`, `RUNNING`, `NEEDS_REVIEW` and `FAILED`. Inspections begin as `PENDING`, may become `RUNNING`, then finish as `PASS`, `FAIL`, `REVIEW` or `ERROR`. `PASS` represents the configured visual checks; it is not, by itself, a plant release authorization.

## AI provider configuration

`.env.example` documents all supported settings. Keep actual credentials in `.env` or the deployment environment; do not commit secrets or copy them into logs.

### Provider selection and authorization

| Setting | Purpose |
| --- | --- |
| `APP_MODE` | `demo`, `development` or `production`. Production configuration rejects mock inference and disabled TLS verification. |
| `VISION_PROVIDER` | `auto`, `abby`, `gemini` or `mock`. `auto` prefers Abby when its key and model are configured; demo mode can use the clearly labeled simulation when they are absent. |
| `ENABLE_PROVIDER_FALLBACK` | Defaults to `false`. Gemini fallback is limited to eligible transient Abby failures and requires Gemini configuration and data-processing approval. |
| `PANEL_ALLOW_PROVIDER_UPLOAD` | Must be `true` for live provider uploads from the Django inspection workflow, after IT authorization. |
| `ALLOW_EXTERNAL_IMAGE_PROCESSING` | Required before images can be sent to Gemini outside the ABB network. |
| `GEMINI_DATA_APPROVAL_REF` | Records the authorization reference required for Gemini data processing and production fallback. |

The Django portal remains available when a provider is unavailable, missing credentials or unreachable. Inference-dependent jobs report provider/configuration errors; no provider call is made during Django initialization. The mock provider is for local demonstration and tests only, not real inspections.

### Abby settings

Configure `ABBY_API_KEY`, `ABBY_MODEL`, `ABBY_BASE_URL`, `ABBY_CHAT_PATH`, and, where needed, `ABBY_AUTH_HEADER`, `ABBY_AUTH_SCHEME`, `ABBY_IMAGE_FORMAT` and `ABBY_RESPONSE_MODE`. Optional model parameters include `ABBY_REASONING_EFFORT`, `ABBY_MAX_OUTPUT_TOKENS` and `ABBY_TEMPERATURE`. Use the exact model and request contract approved for the ABB gateway; confirm supported image and structured-output formats with the gateway owner before live use.

### Gemini settings

Configure `GEMINI_API_KEY` and `GEMINI_MODEL` only when Gemini use is approved. Optional settings include `GEMINI_THINKING_LEVEL` or `GEMINI_THINKING_BUDGET` (set at most one), `GEMINI_EXPLICIT_CACHE`, `GEMINI_CACHE_MIN_TOKENS`, `GEMINI_CACHE_TTL_S` and `GEMINI_MAX_OUTPUT_TOKENS`. Gemini image processing sends data outside the ABB network and must follow organizational approval and retention requirements.

### Pipeline and image settings

The example file also documents request timeouts, bounded provider retries, concurrency and queue limits, TLS verification, CA bundles, image-size limits, crop quality, Set-of-Mark, context caching, image-quality checks, vision proposals and reviewer authorization. Change these only to match the approved operating environment and validated image pipeline.

## Data, evidence and backups

The Django portal uses these local paths:

| Path | Contents |
| --- | --- |
| `data/panelsight.sqlite3` | Projects, users, references, inspections, findings and persistent job state |
| `data/media/` | Uploaded reference and inspection images, plus generated annotations |
| `data/projects/` | Project-organized Golden Reference revisions, reference drafts and inspection-session/device evidence snapshots |
| `data/panelsight_worker.lock` | Worker process lock file; the operating-system lock is released when its process exits |

Back up the database, uploaded media and generated evidence before a migration, upgrade or restore. For a filesystem backup, stop `runserver` first so its managed worker also stops and SQLite is quiescent. Keep backups outside the live data directory and follow the site's retention controls for inspection images and evidence. Never reset or delete migration history to bypass a schema error.

For a local backup before migration:

```powershell
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backup = "backups\PanelSight_$stamp"
New-Item -ItemType Directory -Force -Path $backup | Out-Null
Copy-Item data\panelsight.sqlite3 $backup
if (Test-Path data\media) { Copy-Item data\media $backup -Recurse }
if (Test-Path data\projects) { Copy-Item data\projects $backup -Recurse }
```

## Updating an existing installation

Preserve `.venv`, `.env`, the database, uploaded media and evidence. From the project directory:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py showmigrations
```

After backing up `data`, apply migrations required by the code update:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

To verify model and migration state during development:

```powershell
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Migration `0005_sessions_and_observation_artifacts` adds inspection sessions, session requirements, idempotency keys, reference review artifacts and crop/annotation fields. Back up `data` and apply migrations with `manage.py migrate` before starting an updated installation.

## Testing and verification

Install development dependencies separately from the runtime requirements:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Run the local checks and unified pytest suite:

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py showmigrations
.\.venv\Scripts\python.exe -m pytest -q
```

Pytest-django runs both the original PanelSight engine tests under `tests/` and Django application tests in `inspection/tests.py`. It uses a test database. The `tests/ui` Tkinter smoke test is excluded from the default run and should be run separately on a graphical Windows desktop:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\ui -q -o addopts=""
```

The suite uses local fixtures and test storage and does not require live Abby or Gemini credentials. Async provider tests use Python's `asyncio` directly; pytest-asyncio is not required. `manage.py test inspection` is also available for the Django app tests, while `python -m pytest -q` is the recommended unified command.

For a local browser and worker smoke test, start `runserver`, submit a reference-generation job and confirm it reaches the review page, then submit an inspection against an approved reference and confirm its result updates. Check the terminal for worker startup or failure messages. Do not describe provider behavior as live-verified unless it was tested with approved credentials and data.

## Production deployment

Django's `runserver` is for local development only. Production requires a separate WSGI deployment and a separately supervised worker that uses the same release, database and environment. Do not run both the automatic debug-server worker and an external production worker against the same local database.

Before deployment:

1. Use `config.settings_production` and set a strong `PANEL_SECRET_KEY`, production `PANEL_ALLOWED_HOSTS` and any required `PANEL_CSRF_TRUSTED_ORIGINS`.
2. Configure secure cookies, TLS termination and proxy settings with the deployment owner. Keep Django admin and uploaded evidence behind the site's access controls.
3. Back up the database and all media/evidence before applying migrations.
4. Run `check --deploy`, collect static files and migrate as release steps.
5. Serve the WSGI application with Waitress or another approved WSGI server behind an HTTPS reverse proxy.
6. Run `manage.py run_panelsight_worker` under a process supervisor with the same settings and environment.
7. Obtain approval for provider endpoints, model IDs, data transfer, retention, user roles and image-validation performance before operational use.

Example PowerShell release commands (adapt hostnames, paths and process supervision to the target environment):

```powershell
$env:DJANGO_SETTINGS_MODULE = 'config.settings_production'
.\.venv\Scripts\python.exe manage.py check --deploy
.\.venv\Scripts\python.exe manage.py collectstatic --noinput
.\.venv\Scripts\python.exe manage.py migrate --noinput
```

Start the WSGI server and worker as separately supervised production processes. For example, in separate service-managed processes:

```powershell
$env:DJANGO_SETTINGS_MODULE = 'config.settings_production'
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8080 config.wsgi:application
```

```powershell
$env:DJANGO_SETTINGS_MODULE = 'config.settings_production'
.\.venv\Scripts\python.exe manage.py run_panelsight_worker
```

Serve `STATIC_ROOT` through the reverse proxy or web server, protect media and evidence paths, and do not expose the Django development server to public traffic. Production readiness still depends on review of provider contracts, access control, retention, proxy/static/media serving and validated false-pass performance.

## Project layout

```text
config/                         Django settings, URLs, WSGI/ASGI and runserver lifecycle
inspection/                     Django models, views, forms, templates and management commands
inspection/migrations/          Database schema history
panelsight/                     Image pipeline, domain models, providers and verification logic
tests/                          Engine unit, integration, regression and GUI tests
references/                     Reference schemas and project reference material
sample_images/                  Local sample images and demonstration truth fixtures
data/                           Local database, uploads, worker lock and generated evidence
requirements.txt                Runtime dependencies
requirements-dev.txt            Test and development dependencies
```

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `No Python at ...` from `.venv` | Read `.venv\pyvenv.cfg` and restore its referenced Python 3.11 installation. A venv cannot start without its base interpreter. Avoid recreating an established environment unless deliberately rebuilding it. |
| `No module named pytest` | Install development dependencies with `python.exe -m pip install -r requirements-dev.txt`. |
| Pending migrations or `makemigrations --check` reports changes | Back up `data`, inspect `showmigrations`, then run `manage.py migrate`. Do not reset the database or fake migrations. |
| Port 8000 is in use | Start locally with `manage.py runserver 127.0.0.1:8001` and open [http://127.0.0.1:8001/](http://127.0.0.1:8001/). |
| Worker fails during startup | Read the runserver terminal. Check the Python environment, database migration state and whether another worker already holds the process lock. Stop an independently started worker before using the automatic local supervisor. |
| Jobs remain queued | Confirm the worker started successfully in the runserver terminal. Provider outages and invalid credentials should appear as job errors; restart the local server after correcting configuration to recover interrupted work. |
| Abby request or VPN/network errors | Confirm ABB VPN/network access, `ABBY_BASE_URL`, `ABBY_CHAT_PATH`, the authorized `ABBY_MODEL`, credentials, TLS and the gateway's accepted request format. |
| Gemini authorization or request errors | Confirm the approval reference, `ALLOW_EXTERNAL_IMAGE_PROCESSING`, model and credentials. Gemini fallback is disabled unless explicitly enabled. |
| Static files missing locally | Start with `manage.py runserver` and confirm `django.contrib.staticfiles` is enabled. In production, run `collectstatic` and configure the web server to serve `STATIC_ROOT`. |
| Reference or image upload is rejected | Use JPEG, PNG or WEBP files within the configured image size and pixel limits. Check the form message for a corrupt image, invalid extension/MIME combination or oversized upload. |

For operator steps, see [docs/OPERATOR_SOP.md](docs/OPERATOR_SOP.md). Architecture notes are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and known production gaps are tracked in [docs/PRODUCTION_GAPS.md](docs/PRODUCTION_GAPS.md).
