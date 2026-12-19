# Inspection Output

The Inspection Output card displays persisted panel attempts, device progress and optional evidence review. The panel can be submitted directly from its collapsed record. Saved label corrections are used at submission and the original perception remains available.

## Queue and evidence

- Summary counts and filters use the current session's authorized panel records. Panel ID search is case-insensitive. Each page contains up to 20 attempts.
- Device progress comes from stored job states. Processing includes pending comparisons in the summary and filter. Submitted appears after all device comparisons finish without a comparison error. Manufacturing verdicts remain on the existing results page.
- Expanded panels show devices in attention order. Device evidence loads on expansion, with validated pixel coordinates used for selectable SVG boxes. Image links open the authorized crop and annotation views. Zoom and pan affect the display only.
- Edits use the existing revision check. Unrelated queue changes preserve open records and edits. Filtering a record out provides a return action for its unsaved edits.
- Panel submission publishes all usable device evidence atomically and dispatches existing comparison services in the background. The existing worker and persisted claims support recovery.

## Files

Created

- `webapp/services/panel_output.py`
- `webapp/static/webapp/js/panel_queue.js`
- `webapp/static/webapp/js/panel_viewer.js`
- `webapp/templates/webapp/_panel_image_viewer.html`
- `webapp/templates/webapp/_panel_queue_pages.html`
- `webapp/templates/webapp/_panel_queue_summary.html`
- `Docs/Inspection_Output_Optimization.md`

Modified

- `webapp/panel_views.py`, `webapp/urls.py`, `webapp/access.py`
- `webapp/services/panels.py`, `webapp/management/commands/process_panel_queue.py`
- `webapp/templates/webapp/panel_inspect.html`, `_panel_queue.html`, `_panel_device_output.html`
- `webapp/static/webapp/css/app.css`, `webapp/static/webapp/js/panel_workflow.js`
- `tests/test_panel_workflow.py`

No model migration or new dependency is required.

## Local verification

From the repository root in PowerShell

```powershell
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py runserver
```

Open `http://127.0.0.1:8000/inspect/`. Prepare device images for a panel and click Inspect. Open a panel to inspect device states, optionally expand a device and save corrections, then submit the panel for comparison. Use View Results to open the filtered results page.

For a continuously running recovery worker, use a second terminal

```powershell
.venv\Scripts\python.exe manage.py process_panel_queue --watch
```

Run offline checks with

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Live inspection requires the configured ABBY connection and credentials. The automated workflow and browser checks use synthetic perception data.

## Verification results

- Full suite `354 passed, 3 skipped, 8 subtests passed`.
- Panel workflow suite `10 passed`, including authorization, pagination, recovery and asynchronous comparison coverage.
- Django system checks and migration checks passed. No migrations were generated or planned.
- JavaScript syntax checks passed for the three panel scripts.
- Browser checks covered expansion, box selection, zoom, enlargement, edit recovery and saving, independent retry, direct submission and filtered results.

## Interaction references

The implementation adapts selection, filtering and evidence-viewing patterns to the existing PanelSight interface.

- [CVAT objects sidebar](https://docs.cvat.ai/docs/annotation/annotation-editor/objects-sidebar/) for linked object selection.
- [Label Studio rectangle labels](https://labelstud.io/tags/rectanglelabels) for image regions linked to labels.
- [FiftyOne App](https://docs.voxel51.com/user_guide/app.html) for filtering and focused inspection.
- [Open AOI](https://github.com/Aman9y/open-aoi) for original and annotated evidence views and inspection history.

## Limitations

The browser checks used an isolated local database and synthetic images. Live ABBY inference and factory-floor devices were not tested. Queue updates poll every 15 seconds while the page is visible. Run the recovery worker for continued processing when no inspection page is open.
