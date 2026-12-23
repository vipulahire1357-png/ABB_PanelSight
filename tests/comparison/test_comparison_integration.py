"""Django adapter integration tests (mandatory items 53-58, 29, 31, 33).

Run with Django's runner (pytest-django is not required):
    python manage.py test tests.comparison.test_comparison_integration -v 2
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
import uuid
from pathlib import Path

from django.test import TestCase, override_settings

from comparison_engine import synthetic as syn
from webapp.models import ComparisonResult, GoldenReference, Inspection, Project
from webapp.services.comparison import (ComparisonPersistenceError, compare_inspection, compare_inspection_safely,
                                        latest_comparison, panel_overview, pending_inspections, run_comparison,
                                        validate_reference_integrity)


class ComparisonIntegrationTests(TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="panelsight-p4-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.override = override_settings(REFERENCE_ROOT=self.root)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.project = Project.objects.create(name="Integration Project")
        self.case = syn.make_case()
        self.reference = self._create_reference(self.case)
        self.inspection = self._create_inspection(self.case, self.reference, attempt=1)

    # ------------------------------------------------------------------ fixtures
    def _class_folder(self, reference_id, device_class="VMR"):
        folder = self.root / f"Integration_Project__{self.project.folder_id}" / f"{device_class}__{reference_id}"
        (folder / "Images").mkdir(parents=True, exist_ok=True)
        (folder / "Metadata").mkdir(parents=True, exist_ok=True)
        return folder

    def _create_reference(self, case, device_class="VMR"):
        ref_id = uuid.uuid4()
        folder = self._class_folder(ref_id, device_class)
        meta = copy.deepcopy(case.ref_meta)
        meta["golden_reference_id"] = str(ref_id)
        meta["project"]["id"] = str(self.project.id)
        meta["project"]["folder_id"] = str(self.project.folder_id)
        meta["device_class"]["name"] = device_class
        meta["image_hashes"]["source_sha256"] = syn.sha(case.reference_image)
        meta["image_hashes"]["annotated_sha256"] = syn.sha(b"annotation")
        (folder / "Images" / "0000_golden_reference.png").write_bytes(case.reference_image)
        (folder / "Images" / "0000_source.png").write_bytes(case.reference_image)
        (folder / "Images" / "0000_golden_reference_annotated.jpg").write_bytes(b"annotation")
        (folder / "Metadata" / "0000_golden_reference.json").write_bytes(syn.dumps(meta))
        rel = lambda name: (folder / name).relative_to(self.root).as_posix()
        return GoldenReference.objects.create(
            id=ref_id, project=self.project, device_class=device_class, device_name="VMR", admin_name="Admin",
            image_path=rel("Images/0000_source.png"), cropped_image_path=rel("Images/0000_golden_reference.png"),
            annotated_image_path=rel("Images/0000_golden_reference_annotated.jpg"),
            metadata_path=rel("Metadata/0000_golden_reference.json"), metadata=meta,
            original_metadata=meta["original_perception"], corrections=[])

    def _create_inspection(self, case, reference, attempt=1, panel_id="PNL-001", mutate=None):
        folder = self._class_folder(reference.id, reference.device_class)
        inspection_id = uuid.uuid4()
        ref_bytes = (folder / "Metadata" / "0000_golden_reference.json").read_bytes()
        meta = copy.deepcopy(case.insp_meta)
        meta["inspection_id"] = str(inspection_id)
        meta["project"] = {"id": str(self.project.id), "name": self.project.name}
        meta["golden_reference"] = {"id": str(reference.id), "version": 1, "metadata_sha256": syn.sha(ref_bytes),
                                    "image_sha256": reference.metadata["image_hashes"]["canonical_sha256"]}
        meta["panel_id"] = panel_id
        meta["attempt"] = attempt
        meta["image_hashes"]["source_sha256"] = syn.sha(case.inspection_image)
        meta["image_hashes"]["annotated_sha256"] = syn.sha(b"a")
        if mutate:
            mutate(meta)
        base = f"{attempt:04d}_{panel_id}_{inspection_id}"
        (folder / "Images" / f"{base}.png").write_bytes(case.inspection_image)
        (folder / "Images" / f"{base}_source.png").write_bytes(case.inspection_image)
        (folder / "Images" / f"{base}_annotated.jpg").write_bytes(b"a")
        (folder / "Metadata" / f"{base}.json").write_bytes(syn.dumps(meta))
        from webapp.models import InspectionDraft
        draft = InspectionDraft.objects.create(
            session_key=f"s-{inspection_id}", project=self.project, golden_reference=reference, panel_id=panel_id,
            associate_name="Associate", reference_metadata_sha256=syn.sha(ref_bytes),
            reference_image_sha256=reference.metadata["image_hashes"]["canonical_sha256"],
            state=InspectionDraft.State.SUBMITTED)
        return Inspection.objects.create(
            id=inspection_id, source_draft=draft, golden_reference=reference, panel_id=panel_id,
            associate_name="Associate", attempt_number=attempt, device_name="VMR", device_id="BAR1",
            source_image_path=f"Images/{base}_source.png", image_path=f"Images/{base}.png",
            annotated_image_path=f"Images/{base}_annotated.jpg", metadata_path=f"Metadata/{base}.json",
            original_perception=meta["original_perception"], perception=meta["perception"], metadata=meta,
            corrections=[], processing_status="COMPLETE", comparison_status=Inspection.ComparisonStatus.PENDING,
            reference_metadata_sha256=syn.sha(ref_bytes),
            reference_image_sha256=reference.metadata["image_hashes"]["canonical_sha256"])

    # ------------------------------------------------------------------ tests
    def test_compare_persists_result_and_updates_lifecycle_status(self):
        result = compare_inspection(self.inspection.id)
        self.assertEqual(result.status.value, "PASS")
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.comparison_status, "PASS")
        record = ComparisonResult.objects.get(inspection=self.inspection)
        self.assertEqual(record.status, "PASS")
        self.assertEqual(record.result["schema_version"], "panelsight.comparison.v3")
        self.assertTrue(record.result_path.startswith(f"Comparisons/{self.inspection.id}/"))
        published = self._class_folder(self.reference.id) / record.result_path
        self.assertTrue(published.is_file())
        self.assertEqual(json.loads(published.read_text())["status"], "PASS")

    def test_54_duplicate_execution_is_idempotent(self):
        first = compare_inspection(self.inspection.id)
        second = compare_inspection(self.inspection.id)
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 1)
        files = list((self._class_folder(self.reference.id) / "Comparisons" / str(self.inspection.id)).iterdir())
        self.assertEqual(len(files), 1)

    def test_58_recomparison_with_new_revision_is_preserved(self):
        compare_inspection(self.inspection.id)
        again = compare_inspection(self.inspection.id, new_revision=True)
        self.assertEqual(again.revision, 2)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)
        self.assertEqual(latest_comparison(self.inspection).revision, 2)

    def test_55_multiple_attempts_keep_separate_results(self):
        fail_case = syn.make_case(insp_spec=syn.Spec(upper=["-X", "-Y", "-Z", "-W"], lower=["-1", "-2", "-3"]))
        second = self._create_inspection(fail_case, self.reference, attempt=2)
        compare_inspection(self.inspection.id)
        compare_inspection(second.id)
        self.assertEqual(ComparisonResult.objects.get(inspection=self.inspection).status, "PASS")
        self.assertEqual(ComparisonResult.objects.get(inspection=second).status, "FAIL")
        overview = panel_overview(self.project, "PNL-001")
        self.assertEqual(overview["devices"][0]["attempt_number"], 2)
        self.assertEqual(overview["panel_status"], "FAIL")

    def test_53_archived_project_history_still_comparable(self):
        self.project.is_archived = True
        self.project.save(update_fields=["is_archived"])
        result = compare_inspection(self.inspection.id)
        self.assertEqual(result.status.value, "PASS")
        self.assertEqual(validate_reference_integrity(self.reference).metadata_sha256,
                         self.inspection.reference_metadata_sha256)

    def test_50_tampered_inspection_image_is_error_not_pass(self):
        folder = self._class_folder(self.reference.id)
        other = syn.make_case(transform=syn.T(5, 5), out_size=(900, 600))
        (folder / self.inspection.image_path).write_bytes(other.inspection_image)
        result = compare_inspection(self.inspection.id)
        self.assertEqual(result.status.value, "ERROR")
        self.assertEqual(result.errors[0].code, "IMAGE_HASH_MISMATCH")
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.comparison_status, "ERROR")

    def test_49_tampered_reference_metadata_is_error(self):
        folder = self._class_folder(self.reference.id)
        path = folder / "Metadata" / "0000_golden_reference.json"
        meta = json.loads(path.read_text())
        meta["admin_name"] = "Someone Else"
        path.write_text(json.dumps(meta))
        result = compare_inspection(self.inspection.id)
        self.assertEqual(result.status.value, "ERROR")
        self.assertEqual(result.errors[0].code, "INVALID_REFERENCE_METADATA")

    def test_51_missing_inspection_file_is_error_and_retryable(self):
        folder = self._class_folder(self.reference.id)
        (folder / self.inspection.image_path).unlink()
        result = compare_inspection(self.inspection.id)
        self.assertEqual(result.status.value, "ERROR")
        self.assertEqual(result.errors[0].code, "MISSING_EVIDENCE")
        self.assertIn(self.inspection, pending_inspections(include_errors=True))

    def test_56_persistence_failure_keeps_inspection_pending(self):
        from unittest import mock
        with mock.patch("webapp.services.comparison.ComparisonResult.objects.create", side_effect=RuntimeError("db down")):
            with self.assertRaises(ComparisonPersistenceError):
                compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.comparison_status, "PENDING_COMPARISON")
        self.assertEqual(ComparisonResult.objects.count(), 0)
        self.assertEqual(compare_inspection(self.inspection.id).status.value, "PASS")

    def test_57_file_publication_failure_records_retryable_error(self):
        from unittest import mock
        with mock.patch("webapp.services.comparison.write_bytes", side_effect=OSError("disk full")):
            self.assertEqual(compare_inspection(self.inspection.id).status.value, "ERROR")
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.comparison_status, "ERROR")
        self.assertEqual(ComparisonResult.objects.count(), 1)
        self.assertIn(self.inspection, pending_inspections(include_errors=True))
        self.assertEqual(compare_inspection(self.inspection.id).status.value, "PASS")

    def test_submission_hook_never_raises(self):
        self.assertEqual(compare_inspection_safely(self.inspection.id), "PASS")
        self.assertEqual(compare_inspection_safely(uuid.uuid4()), "PENDING_COMPARISON")

    def test_original_inspection_metadata_is_never_modified(self):
        before = copy.deepcopy(self.inspection.metadata)
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.metadata, before)
        self.assertEqual(self.inspection.metadata["comparison_status"], "PENDING_COMPARISON")

    def test_management_command_compares_pending_inspections(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command("compare_inspections", "--pending", stdout=out)
        self.assertIn("PASS", out.getvalue())
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.comparison_status, "PASS")
        out = StringIO()
        call_command("compare_inspections", "--inspection", str(self.inspection.id), "--new-revision", stdout=out)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)

    def test_path_traversal_in_stored_path_is_rejected(self):
        Inspection.objects.filter(pk=self.inspection.pk).update(image_path="../../etc/passwd")
        self.inspection.refresh_from_db()
        result = compare_inspection(self.inspection.id)
        self.assertEqual(result.status.value, "ERROR")
        self.assertEqual(result.errors[0].code, "MISSING_EVIDENCE")

    def test_run_comparison_does_not_write(self):
        result, folder = run_comparison(self.inspection)
        self.assertEqual(result.status.value, "PASS")
        self.assertEqual(ComparisonResult.objects.count(), 0)
        self.assertFalse((folder / "Comparisons").exists())

    def test_submission_commits_before_comparison_and_repeated_post_is_idempotent(self):
        from tests.auth_helpers import login_admin
        user = login_admin(self.client)
        from unittest.mock import patch
        from django.test import override_settings
        from django.urls import reverse
        from comparison_engine import ComparisonEngine
        from webapp.models import InspectionDraft
        from webapp.services.storage import draft_dir

        with override_settings(MEDIA_ROOT=self.root / "drafts"):
            self.client.get(reverse("webapp:inspect"))
            draft = InspectionDraft.objects.create(
                created_by=user, session_key=self.client.session.session_key, project=self.project, golden_reference=self.reference,
                panel_id="PNL-002", associate_name="Associate", state=InspectionDraft.State.READY,
                original_perception=self.case.insp_meta["original_perception"],
                perception=self.case.insp_meta["perception"], corrections=[],
                crop_box={"x": 0, "y": 0, "width": 900, "height": 600},
                reference_metadata_sha256=self.inspection.reference_metadata_sha256,
                reference_image_sha256=self.inspection.reference_image_sha256, reference_version=1)
            folder = draft_dir(draft.session_key, str(draft.id))
            (folder / "source.png").write_bytes(self.case.inspection_image)
            (folder / "crop.png").write_bytes(self.case.inspection_image)
            root = self.root / "drafts"
            draft.source_image_path = (folder / "source.png").relative_to(root).as_posix()
            draft.crop_image_path = (folder / "crop.png").relative_to(root).as_posix()
            draft.save()
            engine = ComparisonEngine()
            with patch("webapp.services.comparison._engine", return_value=engine), \
                 patch.object(engine, "compare", wraps=engine.compare) as compare_call, \
                 patch("webapp.services.inspections.run_inspection", side_effect=AssertionError("unexpected ABBY")):
                url = reverse("webapp:inspection_submit", args=[draft.id])
                body = json.dumps({"revision": 1, "confirmed": True})
                first = self.client.post(url, body, content_type="application/json")
                second = self.client.post(url, body, content_type="application/json")
                self.assertEqual(first.status_code, 200)
                self.assertEqual(second.status_code, 200)
                self.assertEqual(first.json()["inspection_id"], second.json()["inspection_id"])
                self.assertEqual(first.json()["comparison_status"], "PASS")
                self.assertEqual(compare_call.call_count, 1)
            submitted = Inspection.objects.get(source_draft=draft)
            self.assertEqual(ComparisonResult.objects.filter(inspection=submitted).count(), 1)
            self.assertEqual(submitted.metadata["comparison_status"], "PENDING_COMPARISON")
            self.assertFalse(folder.exists())

    def test_submission_survives_comparison_failure(self):
        from tests.auth_helpers import login_admin
        user = login_admin(self.client)
        from unittest.mock import patch
        from django.test import override_settings
        from django.urls import reverse
        from webapp.models import InspectionDraft
        from webapp.services.storage import draft_dir

        with override_settings(MEDIA_ROOT=self.root / "drafts"):
            self.client.get(reverse("webapp:inspect"))
            draft = InspectionDraft.objects.create(
                created_by=user, session_key=self.client.session.session_key, project=self.project, golden_reference=self.reference,
                panel_id="PNL-003", associate_name="Associate", state=InspectionDraft.State.READY,
                original_perception=self.case.insp_meta["original_perception"],
                perception=self.case.insp_meta["perception"], corrections=[],
                crop_box={"x": 0, "y": 0, "width": 900, "height": 600},
                reference_metadata_sha256=self.inspection.reference_metadata_sha256,
                reference_image_sha256=self.inspection.reference_image_sha256, reference_version=1)
            folder = draft_dir(draft.session_key, str(draft.id))
            (folder / "source.png").write_bytes(self.case.inspection_image)
            (folder / "crop.png").write_bytes(self.case.inspection_image)
            root = self.root / "drafts"
            draft.source_image_path = (folder / "source.png").relative_to(root).as_posix()
            draft.crop_image_path = (folder / "crop.png").relative_to(root).as_posix()
            draft.save()
            with patch("webapp.services.comparison.write_bytes", side_effect=OSError("disk full")):
                response = self.client.post(reverse("webapp:inspection_submit", args=[draft.id]),
                    json.dumps({"revision": 1, "confirmed": True}), content_type="application/json")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["comparison_status"], "ERROR")
            submitted = Inspection.objects.get(source_draft=draft)
            self.assertEqual(submitted.metadata["comparison_status"], "PENDING_COMPARISON")
            self.assertEqual(compare_inspection(submitted.id).status.value, "PASS")

    def test_reference_version_mismatch_and_binding_hash_are_errors(self):
        folder = self._class_folder(self.reference.id)
        path = folder / self.inspection.metadata_path
        original = copy.deepcopy(self.inspection.metadata)
        for field, value, expected in (("version", 2, "REFERENCE_VERSION_MISMATCH"),
                                       ("metadata_sha256", "0" * 64, "REFERENCE_HASH_MISMATCH")):
            meta = copy.deepcopy(original)
            meta["golden_reference"][field] = value
            path.write_bytes(syn.dumps(meta))
            Inspection.objects.filter(pk=self.inspection.pk).update(metadata=meta)
            self.inspection.refresh_from_db()
            result = compare_inspection(self.inspection.id)
            self.assertEqual(result.status.value, "ERROR")
            self.assertEqual(result.errors[0].code, expected)

    def test_claim_blocks_concurrent_comparison(self):
        from webapp.services.comparison import ComparisonBusy, _claim
        token = _claim(self.inspection.id)
        try:
            with self.assertRaises(ComparisonBusy):
                compare_inspection(self.inspection.id)
            self.assertFalse(ComparisonResult.objects.exists())
        finally:
            Inspection.objects.filter(pk=self.inspection.pk, comparison_claim=token).update(
                comparison_claim=None, comparison_claim_until=None)

    def test_configuration_change_and_cached_result_recovery(self):
        from comparison_engine import ComparisonConfig, ComparisonEngine
        first = compare_inspection(self.inspection.id)
        changed = compare_inspection(self.inspection.id, engine=ComparisonEngine(
            ComparisonConfig(gate_pitch_fraction=0.4)))
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(changed.revision, 2)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)
        record = ComparisonResult.objects.get(inspection=self.inspection, fingerprint=first.fingerprint)
        folder = self._class_folder(self.reference.id)
        old_path = folder / record.result_path
        old_path.write_bytes(b"corrupted")
        recovered = compare_inspection(self.inspection.id)
        record.refresh_from_db()
        self.assertEqual(recovered.fingerprint, first.fingerprint)
        self.assertEqual(old_path.read_bytes(), b"corrupted")
        self.assertNotEqual(folder / record.result_path, old_path)
        self.assertEqual(latest_comparison(self.inspection).id, record.id)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)
