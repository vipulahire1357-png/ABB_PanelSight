"""Verify the additive Phase 4 migration against populated Phase 3 data."""
from copy import deepcopy

from django.db import connections
from django.db.migrations.executor import MigrationExecutor


def test_phase4_migration_preserves_phase3_evidence(tmp_path, django_db_blocker):
    alias = "phase4_migration_test"
    config = deepcopy(connections.databases["default"])
    config["NAME"] = str(tmp_path / "migration.sqlite3")
    connections.databases[alias] = config
    connection = connections[alias]
    try:
        with django_db_blocker.unblock():
            before = [("webapp", "0004_inspectiondraft_one_active_inspection_draft_per_session")]
            executor = MigrationExecutor(connection)
            executor.migrate(before)
            apps = executor.loader.project_state(before).apps
            Project = apps.get_model("webapp", "Project")
            Reference = apps.get_model("webapp", "GoldenReference")
            Draft = apps.get_model("webapp", "InspectionDraft")
            Inspection = apps.get_model("webapp", "Inspection")
            project = Project.objects.using(alias).create(name="Migration fixture", is_archived=True)
            reference = Reference.objects.using(alias).create(
                project=project, device_class="Class A", metadata={"reference": "original"},
                original_metadata={"reference": "original"})
            draft = Draft.objects.using(alias).create(
                project=project, golden_reference=reference, session_key="migration",
                panel_id="P1", associate_name="Operator", state="submitted",
                reference_metadata_sha256="a" * 64, reference_image_sha256="b" * 64)
            inspection = Inspection.objects.using(alias).create(
                source_draft=draft, golden_reference=reference, panel_id="P1", associate_name="Operator",
                attempt_number=1, original_perception={"original": 1}, perception={"reviewed": 1},
                metadata={"immutable": True}, processing_status="COMPLETE",
                reference_metadata_sha256="a" * 64, reference_image_sha256="b" * 64)

            after = [("webapp", "0005_comparison_results")]
            executor = MigrationExecutor(connection)
            executor.migrate(after)
            apps = executor.loader.project_state(after).apps
            saved = apps.get_model("webapp", "Inspection").objects.using(alias).get(pk=inspection.pk)
            assert saved.golden_reference_id == reference.pk
            assert saved.source_draft_id == draft.pk
            assert saved.original_perception == {"original": 1}
            assert saved.perception == {"reviewed": 1}
            assert saved.metadata == {"immutable": True}
            assert saved.comparison_status == "PENDING_COMPARISON"
            assert saved.current_comparison_id is None and saved.comparison_claim is None
            assert apps.get_model("webapp", "Project").objects.using(alias).get(pk=project.pk).is_archived
            assert not apps.get_model("webapp", "ComparisonResult").objects.using(alias).exists()
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]
