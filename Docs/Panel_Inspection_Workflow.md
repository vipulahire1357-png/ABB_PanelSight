# Panel inspection workflow

## Using the application

1. In Inspection Setup, create a project and register each device with its name and an image. Confirm the crop before generating and submitting the Golden Reference.
2. Select the project in Image Preparation and Inspect. Enter the panel ID and inspector name.
3. Select each available device, confirm its crop and submit the image. The pending list supports replacement and removal.
4. Click Inspect to queue independent perception for the prepared devices.
5. When processing finishes, open the panel to inspect or correct individual OCR values if needed. Submit for Comparison sends the complete panel to the existing comparison service.
6. Open device reports from Inspection Output or Inspection Result and Review. Inspection History remains available for archived projects.

Device names come from the registered references. Device IDs and ferrule IDs remain visual observations. Crop selection supports moving and resizing with eight handles and uses the original image resolution.

## Local setup

Install the dependencies and configure `.env` as described in [README](../README.md). Live perception requires an authorized ABBY key and network access.

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py runserver
```

Open `http://127.0.0.1:8000/`. The application resumes queued jobs during inspection-page polling. For processing after a server restart without an open browser, run the queue worker in a second terminal.

```powershell
.\.venv\Scripts\python.exe manage.py process_panel_queue --watch
```

Run `process_panel_queue` without `--watch` for a single queue pass. Concurrency follows the existing ABBY limit. Authenticated inspectors can explicitly resume their own unfinished batches in a new session. Pending images remain bound to the session that prepared them. Local anonymous sessions require the original browser session.

## Verification

```powershell
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest -q
```

If Windows temporary-folder permissions interfere with pytest, use a fresh disposable directory.

```powershell
$testTemp = Join-Path (Get-Location) ('.pytest-run-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest -q --basetemp $testTemp
```

The offline panel tests use synthetic images and a stubbed perception provider with the existing deterministic comparison engine. Live ABBY inference requires separate testing with authorized credentials and images.

## Persistence and compatibility

Migration `webapp.0007_panel_inspection_workflow` adds panel batches, optional batch relationships, queue claims and pending-image hashes. Existing records retain their original fields and evidence. The comparison adapter projects the operator-entered name for new panel inspections when reading a legacy reference, while retaining the original reference bytes and verified digest.

Completed comparisons keep the existing attempt numbers, evidence checks and revision storage. Unfinished jobs retain their state in the database and can be recovered after an expired processing claim. Failed devices can be retried individually.

The SQLite queue limits active panel jobs across workers using `ABBY_MAX_CONCURRENCY`. The existing admission limit also applies to perception requests within each application process. Configure the total gateway capacity for the number of processes running.

## Files changed

New files

- `webapp/services/panels.py`, `webapp/panel_views.py`
- `webapp/management/commands/process_panel_queue.py`
- `webapp/migrations/0007_panel_inspection_workflow.py`
- `webapp/static/webapp/js/panel_workflow.js`
- `webapp/templates/webapp/panel_inspect.html`, `_panel_queue.html`, `_panel_device_output.html` in the same directory
- `tests/test_panel_workflow.py`, this guide

Updated files

- `inspection_engine/` — `cli.py`, `engine.py`, `evaluation.py`, `prompts.py`, `schemas.py`, `validation.py`
- `comparison_engine/` — `engine.py`, `input_validation.py`
- `webapp/` — `access.py`, `forms.py`, `history_views.py`, `inspection_views.py`, `models.py`, `review_views.py`, `urls.py`, `views.py`
- `webapp/services/` — `comparison.py`, `corrections.py`, `inspections.py`, `review.py`
- `webapp/management/commands/cleanup_drafts.py`
- `webapp/static/webapp/` — `css/app.css`, `js/workflow.js`, `js/inspection_workflow.js`, `js/history_workflow.js`, `js/review_workflow.js`
- `webapp/templates/webapp/` — `inspection_setup.html`, `image_preparation_inspect.html`, `inspection_results.html`, `inspection_review.html`, `inspection_history.html`, `_history_controls.html`
- `tests/test_engine.py`, `tests/test_schemas.py`, `README.md`

## Verification scope

The INLVS acceptance tests cover VMR, Fuse, MCB and Terminal Block, direct submission, selective correction, retry, invalid evidence, isolation, duplicate requests, session recovery and legacy references. Browser checks used an isolated local database and synthetic perception. Live ABBY inference remains unverified.

The full offline suite passed with 350 tests passed, 3 skipped and 8 subtests passed. Django system and migration checks and JavaScript syntax checks also passed.
