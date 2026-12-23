# Vertical Golden Reference workflow

## 1. Inspection Setup

Administrators create or archive projects, establish a source panel and vertical, prepare named device crops, then generate the group. Preparation reuses the existing camera and manual crop controls. Preparing a device stores its source and canonical PNG without calling ABBY. Prepared devices can be replaced or removed before generation. Switching groups preserves their drafts.

Submitted References filters by project and vertical, defaults to All Verticals, and expands groups and individual evidence on demand. Device views reuse the evidence viewer, with linked boxes, per-device ferrule tables, OCR correction and structured metadata.

## 2. Reference hierarchy

A project and case-insensitive Vertical ID identify one group. Its Panel ID identifies the source panel. Each group contains independently named device references. Device names are unique within the group and may recur in other groups.

## 3. Database and migration

Migration 0015 adds ReferenceGroup and nullable group links to GenerationDraft and GoldenReference. Normalized keys and database constraints enforce group and device uniqueness. Drafts retain image hashes, processing claims and their published reference link. Existing records remain ungrouped.

## 4. Files

Created

- webapp/migrations/0015_vertical_reference_groups.py
- webapp/reference_group_views.py
- webapp/services/reference_groups.py
- webapp/management/commands/process_reference_queue.py
- webapp/static/webapp/js/reference_workflow.js
- webapp/templates/webapp/_legacy_reference_review.html
- webapp/templates/webapp/_reference_device_detail.html
- webapp/templates/webapp/_reference_devices.html
- webapp/templates/webapp/_reference_group_detail.html
- webapp/templates/webapp/_reference_viewer.html
- webapp/templates/webapp/_reference_workspace.html
- tests/test_vertical_reference_groups.py
- Docs/VERTICAL_GOLDEN_REFERENCE_WORKFLOW_REPORT.md

Modified

- webapp/access.py
- webapp/forms.py
- webapp/models.py
- webapp/urls.py
- webapp/views.py
- webapp/services/inspections.py
- webapp/services/panels.py
- webapp/management/commands/cleanup_drafts.py
- webapp/management/commands/reset_users.py
- webapp/static/webapp/css/app.css
- webapp/static/webapp/js/workflow.js
- webapp/templates/webapp/base.html
- webapp/templates/webapp/inspection_setup.html

No files removed.

## 5. Reused components

The existing crop and camera controls, image storage helpers, hierarchical or configured adaptive inference, deterministic annotation, spatial evidence validation, wiring approval, OCR correction and panel evidence viewer are reused. Authentication and CSRF protection apply to the new endpoints.

## 6. Processing and retry

Generate freezes the device collection. Each crop is processed individually with the configured concurrency limits. Valid evidence is published when existing validation and approval requirements are satisfied. Devices requiring review remain available for inline correction and approval. Failed devices can be retried individually without rerunning successful inference. Claims and state persist across refreshes.

Polling resumes queued work. For recovery without an open page, run python manage.py process_reference_queue --watch. An interrupted publication with retained perception can be reviewed after its claim expires.

## 7. Existing data

Legacy references remain available under Legacy references, with their original files and metadata. Existing drafts retain their review controls. No source panels or verticals were inferred for legacy records. The current Inspection selector and direct binding reject grouped references until the Inspection workflow is upgraded. Existing Inspection, Results and History pages retain their workflows.

The legacy generation endpoint remains available to existing administrator clients for compatibility. New setup forms use the grouped workflow.

## 8. Validation

Django checks, migration checks and JavaScript syntax checks passed. Migration 0015 was applied after a verified private database backup. SQLite reported no foreign key violations. The regression suite passed with 847 tests, 3 skipped and 8 subtests passed. The 7 vertical workflow tests passed using isolated databases, temporary evidence storage and mocked inference.

## 9. Limitations

Wiring approval remains required when enabled by the existing configuration. Frozen groups cannot have their device images replaced. Corrupt frozen evidence cannot be retried until the stored evidence is restored. Live provider and browser camera behavior require a deployment environment with provider credentials and a supported secure browser.

Generated pytest temporary directories remain in the workspace. The tool policy blocked the attempted recursive cleanup.

## 10. Next Inspection phase

ReferenceGroup exposes project, source panel, vertical and device membership. GoldenReference retains its existing evidence contract and links to its group. The inspection reference selection and binding services currently exclude grouped references. A future Inspection update can select a vertical and bind its individual references using these relationships, while retaining legacy access.
