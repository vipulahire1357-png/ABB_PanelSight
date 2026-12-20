# Phase 4 integration report

## Architecture and compatibility

The delivered hierarchical engine is installed at the repository root and registered
with setuptools. The application routes v1 pairs to the legacy engine, v2 pairs to
Phase 4, and mixed schemas to an explicit error. The legacy engine retains its
defensive schema rejection. The shared CLI supports both schemas.

New references retain original and reviewed perception, correction history, canonical
images, spatial evidence, terminal models, configuration identity and optional
adaptive verification. Administrator-confirmed terminal rows carry server-recorded
identity and time. Unconfirmed rows remain provisional. Missing or unresolved reference
labels block approval. A replacement reference is a new immutable version.

Inspections use the selected reference's schema and spatial configuration. Comparison
validates the stored bytes and evidence bindings. Authorized administrators can record
an explicit visible-and-empty statement for a projected region. A new comparison
revision retains earlier results. The result pages and history support both schemas,
including hashed OpenCV annotations and separate confirmed and review findings.

The delivered module was tested against the actual Phase 1–3 interfaces. Application
adapters handle result identities, database UUIDs, evidence digests, report headers,
historical loading, versioning and the existing project authorization model. The
hierarchical comparison fingerprint also includes its algorithm version.

## Migrations

- 0008 adds administrator absence attestation records.
- 0009 adds nullable optional verification evidence to drafts.
- 0010 adds immutable reference versions and changes the uniqueness constraint.
  Existing references receive version 1.
- 0011 adds comparison annotation paths and hashes.

## Offline validation

The following commands were run from the project root in PowerShell. Each pytest
run used a new temporary base because the default Windows pytest temporary directory
was inaccessible. No live ABBY requests were made.

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
$env:PYTHONDONTWRITEBYTECODE = "1"
$base = Join-Path $env:TEMP ("panelsight-phase4-delivery-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m pytest -q tests/hierarchical_comparison --basetemp $base --tb=short
$base = Join-Path $env:TEMP ("panelsight-phase4-final-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -m pytest -q --basetemp $base --tb=short
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

The delivered tests passed 54 with zero failures or skips. The complete suite passed
648 with zero failures, 3 skips and 8 passing subtests. Django reported zero system
check issues and no pending migrations.

## Manual verification and production readiness

Follow the [application workflow guide](PHASE_04_APPLICATION_INTEGRATION.md) to migrate,
configure project roles, approve terminal rows and review an absence. Verify the
results and historical revisions using representative panel crops.

The offline integration is validated. Production use still requires deployment
authentication, migrations, operator review and calibration on independently verified
images. Live provider behavior and production image accuracy remain unvalidated.

The original Phase 4 ZIP is preserved. No commit, push or merge was performed.

The extracted staging directory was removed. Command policy blocked recursive and
batched removal of temporary pytest output, so the dedicated test bases remain under
the Windows temporary directory. They are outside the repository.

## Changed files

The following manifest lists files added or modified in this working tree.

### Modified

- `README.md`
- `comparison_engine/cli.py`
- `panelsight/settings.py`
- `pyproject.toml`
- `tests/test_hierarchical_labels.py`
- `tests/test_hierarchical_reference.py`
- `tests/test_panel_photo_workflow.py`
- `webapp/access.py`
- `webapp/forms.py`
- `webapp/history_views.py`
- `webapp/inspection_views.py`
- `webapp/models.py`
- `webapp/panel_views.py`
- `webapp/review_views.py`
- `webapp/services/comparison.py`
- `webapp/services/history.py`
- `webapp/services/inspections.py`
- `webapp/services/integrity_audit.py`
- `webapp/services/panels.py`
- `webapp/services/perception.py`
- `webapp/services/review.py`
- `webapp/services/review_presentation.py`
- `webapp/static/webapp/css/app.css`
- `webapp/static/webapp/js/workflow.js`
- `webapp/templates/webapp/_review_issues.html`
- `webapp/templates/webapp/history_attempt.html`
- `webapp/templates/webapp/inspection_review.html`
- `webapp/templates/webapp/inspection_setup.html`
- `webapp/urls.py`
- `webapp/views.py`

### Added

- `Docs/PHASE_04_INTEGRATION_REPORT.md`
- `Docs/PHASE_04_APPLICATION_INTEGRATION.md`
- `Docs/hierarchical_comparison_config.example.json`
- `Docs/phase04_delivery/INTEGRATION_GUIDE.md`
- `Docs/phase04_delivery/PHASE_04_IMPLEMENTATION_REPORT.md`
- `Docs/phase04_delivery/README.md`
- `hierarchical_comparison/README.md`
- `hierarchical_comparison/__init__.py`
- `hierarchical_comparison/__main__.py`
- `hierarchical_comparison/alignment.py`
- `hierarchical_comparison/assignment.py`
- `hierarchical_comparison/attestations.py`
- `hierarchical_comparison/cli.py`
- `hierarchical_comparison/comparison.py`
- `hierarchical_comparison/config.py`
- `hierarchical_comparison/correspondence.py`
- `hierarchical_comparison/engine.py`
- `hierarchical_comparison/evidence.py`
- `hierarchical_comparison/examples.py`
- `hierarchical_comparison/exceptions.py`
- `hierarchical_comparison/findings.py`
- `hierarchical_comparison/routing.py`
- `hierarchical_comparison/schemas.py`
- `hierarchical_comparison/synthetic.py`
- `hierarchical_comparison/text.py`
- `hierarchical_comparison/visualization.py`
- `tests/hierarchical_comparison/__init__.py`
- `tests/hierarchical_comparison/conftest.py`
- `tests/hierarchical_comparison/helpers.py`
- `tests/hierarchical_comparison/test_hc_integrity.py`
- `tests/hierarchical_comparison/test_hc_repository_fixtures.py`
- `tests/hierarchical_comparison/test_hc_scenarios.py`
- `tests/hierarchical_comparison/test_hc_units.py`
- `tests/hierarchical_comparison/test_hc_visualization_cli.py`
- `tests/test_phase4_workflow.py`
- `webapp/migrations/0008_phase4_absence_attestations.py`
- `webapp/migrations/0009_phase4_optional_verification.py`
- `webapp/migrations/0010_immutable_reference_versions.py`
- `webapp/migrations/0011_comparison_annotations.py`
- `webapp/services/absence_review.py`
- `webapp/services/phase4.py`
- `webapp/services/reporting.py`
- `webapp/templates/webapp/_hierarchical_slots.html`
