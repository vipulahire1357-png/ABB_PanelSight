"""Phase 6 history access tests using only temporary synthetic evidence."""
from tests.auth_helpers import login_admin
import copy
import io
import json
import shutil
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.db import connection
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from comparison_engine import synthetic as syn
from tests.comparison import test_comparison_integration as fixtures
from webapp.models import ComparisonResult, GenerationDraft, GoldenReference, Inspection, InspectionDraft, Project
from webapp.services.comparison import compare_inspection
from webapp.services.projects import active_projects, archive_project


def jpeg(raw):
    with Image.open(io.BytesIO(raw)) as image:
        output = io.BytesIO()
        image.convert("RGB").save(output, format="JPEG")
        return output.getvalue()


class InspectionHistoryTests(TestCase):
    _class_folder = fixtures.ComparisonIntegrationTests._class_folder
    _create_reference = fixtures.ComparisonIntegrationTests._create_reference
    _create_inspection = fixtures.ComparisonIntegrationTests._create_inspection

    def setUp(self):
        login_admin(self.client)
        self.root = Path(tempfile.mkdtemp(prefix="panelsight-history-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        override = override_settings(REFERENCE_ROOT=self.root)
        override.enable()
        self.addCleanup(override.disable)
        self.project = Project.objects.create(name="Integration Project")
        self.case = syn.make_case()
        self.reference = self._create_reference(self.case)
        folder = self._class_folder(self.reference.id)
        annotation = jpeg(self.case.reference_image)
        (self.root / self.reference.annotated_image_path).write_bytes(annotation)
        self.reference.metadata["image_hashes"]["annotated_sha256"] = syn.sha(annotation)
        (self.root / self.reference.metadata_path).write_bytes(syn.dumps(self.reference.metadata))
        self.reference.save(update_fields=["metadata"])
        self.inspection = self.make_inspection("0007-A")
        self.folder = folder

    def make_inspection(self, panel, attempt=1, case=None):
        case = case or self.case
        record = self._create_inspection(case, self.reference, attempt=attempt, panel_id=panel)
        folder = self._class_folder(self.reference.id)
        annotation = jpeg(case.inspection_image)
        (folder / record.annotated_image_path).write_bytes(annotation)
        record.metadata["image_hashes"]["annotated_sha256"] = syn.sha(annotation)
        (folder / record.metadata_path).write_bytes(syn.dumps(record.metadata))
        record.save(update_fields=["metadata"])
        return record

    def url(self, name, *args):
        return reverse("webapp:" + name, args=args)

    def directory(self):
        return self.url("history_directory", self.project.id, self.reference.id)

    def folder_url(self, name):
        return self.url("history_folder", self.project.id, self.reference.id, name)

    def file_url(self, kind, record, role, action="view"):
        return self.url("history_file", self.project.id, self.reference.id, kind, record.id, role, action)

    def test_active_archived_and_empty_project_selection(self):
        archived = Project.objects.create(name="Archived project", is_archived=True)
        empty = Project.objects.create(name="Empty project")
        home = self.client.get(self.url("history"))
        self.assertContains(home, "Archived project — Archived")
        self.assertContains(home, "Integration Project")
        self.assertNotIn(archived, active_projects())
        refs = self.client.get(self.url("history_references", self.project.id)).json()["references"]
        self.assertEqual(refs, [{"id": str(self.reference.id), "name": "VMR"}])
        self.assertEqual(self.client.get(self.url("history_references", archived.id)).json()["references"], [])
        self.assertContains(self.client.get(self.url("history"), {"project": empty.id}), "No Golden References")
        archive_project(self.project)
        self.assertNotIn(self.project, active_projects())
        self.assertEqual(self.client.get(self.directory()).status_code, 200)
        self.project.refresh_from_db()
        self.assertTrue(self.project.is_archived)

    def test_selection_requires_matching_ids_and_open_is_read_only(self):
        other = Project.objects.create(name="Other")
        home = self.url("history")
        self.assertEqual(self.client.get(home, {"project": "invalid"}).status_code, 404)
        self.assertEqual(self.client.get(home, {"project": other.id, "reference": self.reference.id, "open": 1}).status_code, 404)
        self.assertEqual(self.client.get(self.url("history_directory", other.id, self.reference.id)).status_code, 404)
        response = self.client.get(home, {"project": self.project.id, "reference": self.reference.id, "open": 1})
        self.assertRedirects(response, self.directory(), fetch_redirect_response=False)
        self.assertEqual(self.client.post(self.directory()).status_code, 405)

    def test_folder_navigation_and_empty_reference(self):
        self.assertContains(self.client.get(self.directory()), "Evidence folders")
        for folder in ("images", "metadata", "comparisons"):
            response = self.client.get(self.folder_url(folder))
            self.assertContains(response, "Inspection History")
            self.assertContains(response, self.directory())
        comparisons = self.client.get(self.folder_url("comparisons"))
        self.assertContains(comparisons, "No comparison reports")
        self.assertContains(comparisons, "Attempts without comparison reports")
        self.assertContains(comparisons, "0007-A")
        self.assertEqual(self.client.get(self.folder_url("unknown")).status_code, 404)
        self.assertContains(self.client.get(self.folder_url("images"), {"q": "no-match-xyz"}), "No matching evidence")
        self.assertContains(self.client.get(self.folder_url("images")), "Golden Reference")

    def test_reference_without_inspections_and_new_reference_are_visible(self):
        other = self._create_reference(self.case, "Other class")
        refs = self.client.get(self.url("history_references", self.project.id)).json()["references"]
        self.assertIn(str(other.id), [r["id"] for r in refs])
        directory = self.client.get(self.url("history_directory", self.project.id, other.id))
        self.assertContains(directory, "No inspections have been submitted")
        images = self.client.get(self.url("history_folder", self.project.id, other.id, "images"))
        self.assertEqual(len(images.context["entries"]), 3)
        self.assertTrue(all(e["record_id"] == other.id for e in images.context["entries"]))

    def test_order_all_attempts_and_exact_associations(self):
        second_panel = self.make_inspection("0008-B")
        retry = self.make_inspection("0007-A", attempt=2)
        response = self.client.get(self.folder_url("images"))
        entries = response.context["entries"]
        self.assertEqual([e["kind"] for e in entries[:3]], ["reference"] * 3)
        self.assertEqual([e["record_id"] for e in entries[3:]], [self.inspection.id] * 3 + [second_panel.id] * 3 + [retry.id] * 3)
        self.assertEqual(len({e["name"] for e in entries}), 12)
        selected = next(e for e in entries if e["record_id"] == second_panel.id)
        meta = self.client.get(selected["related"])
        self.assertEqual(meta.context["panel"], "0008-B")
        self.assertIn(self.folder_url("images"), meta.context["back_url"])
        self.assertEqual(self.client.get(self.folder_url("metadata"), {"q": "0007-A"}).context["entries"][0]["record_id"], self.inspection.id)

    def test_all_image_roles_stream_original_bytes_and_mime(self):
        paths = {"reference": {"source": self.root / self.reference.image_path, "canonical": self.root / self.reference.cropped_image_path,
                               "annotated": self.root / self.reference.annotated_image_path},
                 "inspection": {"source": self.folder / self.inspection.source_image_path, "canonical": self.folder / self.inspection.image_path,
                                "annotated": self.folder / self.inspection.annotated_image_path}}
        for kind, record in (("reference", self.reference), ("inspection", self.inspection)):
            for role, path in paths[kind].items():
                with self.subTest(kind=kind, role=role):
                    view = self.client.get(self.file_url(kind, record, role))
                    self.assertContains(view, "data-history-image")
                    response = self.client.get(self.file_url(kind, record, role, "download"))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(b"".join(response.streaming_content), path.read_bytes())
                    self.assertEqual(response["Content-Type"], "image/jpeg" if role == "annotated" else "image/png")
                    self.assertIn(path.name, response["Content-Disposition"])
                    self.assertEqual(response["Cache-Control"], "private, no-store")
                    self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                    response.close()

    def test_metadata_view_copy_sections_and_byte_exact_download(self):
        for kind, record, path in (("reference", self.reference, self.root / self.reference.metadata_path),
                                   ("inspection", self.inspection, self.folder / self.inspection.metadata_path)):
            with self.subTest(kind=kind):
                response = self.client.get(self.file_url(kind, record, "metadata"))
                self.assertContains(response, "Original Perception")
                self.assertContains(response, "Corrections")
                self.assertContains(response, "Copy JSON")
                self.assertContains(response, "View image")
                download = self.client.get(self.file_url(kind, record, "metadata", "download"))
                self.assertEqual(b"".join(download.streaming_content), path.read_bytes())
                self.assertEqual(download["Content-Type"], "application/json")
                download.close()

    def test_unsafe_json_is_escaped_and_malformed_or_modified_rejected(self):
        path = self.folder / self.inspection.metadata_path
        data = copy.deepcopy(self.inspection.metadata)
        data["perception"]["test_text"] = '<script>alert("x")</script>'
        self.inspection.metadata = data
        self.inspection.perception = data["perception"]
        self.inspection.save(update_fields=["metadata", "perception"])
        path.write_bytes(syn.dumps(data))
        response = self.client.get(self.file_url("inspection", self.inspection, "metadata"))
        self.assertNotContains(response, '<script>alert("x")</script>')
        self.assertContains(response, "&lt;script&gt;")
        path.write_bytes(b'{"broken":')
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "metadata")).status_code, 409)
        path.write_bytes(syn.dumps({**data, "panel_id": "OTHER"}))
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "metadata", "download")).status_code, 409)

    def test_missing_or_corrupt_file_preserves_other_evidence(self):
        path = self.folder / self.inspection.image_path
        path.unlink()
        self.assertContains(self.client.get(self.folder_url("images")), "Missing file")
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "canonical", "download")).status_code, 404)
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "source")).status_code, 200)
        path.write_bytes(b"not an image")
        self.assertContains(self.client.get(self.file_url("inspection", self.inspection, "canonical")), "Integrity check failed", status_code=409)
        self.assertEqual(path.read_bytes(), b"not an image")

    def test_every_comparison_revision_and_archived_review_context(self):
        first = compare_inspection(self.inspection.id)
        second = compare_inspection(self.inspection.id, new_revision=True)
        archive_project(self.project)
        response = self.client.get(self.folder_url("comparisons"), {"q": "0007-A"})
        self.assertEqual([e["revision"] for e in response.context["entries"]], [1, 2])
        report = self.client.get(response.context["entries"][0]["report"])
        self.assertContains(report, "Historical comparison revision 1")
        self.assertContains(report, "Back to History")
        self.assertContains(report, "q=0007-A")
        self.assertNotContains(report, "Retry comparison")
        self.inspection.refresh_from_db()
        self.assertEqual(str(self.inspection.current_comparison_id), second.comparison_id)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)
        self.assertEqual(self.client.post(self.url("inspection_retry", self.inspection.id) + "?history=1").status_code, 403)
        self.assertNotEqual(first.comparison_id, second.comparison_id)

    def test_missing_and_corrupt_comparison_export_distinguishes_database(self):
        result = compare_inspection(self.inspection.id)
        record = ComparisonResult.objects.get(pk=result.comparison_id)
        export = self.folder / record.result_path
        original = export.read_bytes()
        download = self.client.get(self.file_url("comparison", record, "json", "download"))
        self.assertEqual(b"".join(download.streaming_content), original)
        download.close()
        export.unlink()
        attempt = self.client.get(self.url("history_attempt", self.project.id, self.reference.id, self.inspection.id))
        revision = attempt.context["revisions"][0]
        self.assertFalse(revision["json"])
        self.assertContains(self.client.get(revision["database_json"]), "not the original export file")
        self.assertContains(self.client.get(self.folder_url("comparisons")), "View database JSON")
        self.assertEqual(self.client.get(self.file_url("comparison", record, "json", "download")).status_code, 404)
        self.assertContains(self.client.get(self.file_url("comparison", record, "json") + "?database=1"), "not the original export file")
        report = self.client.get(self.url("inspection_review", self.inspection.id), {"revision": record.id, "history": 1})
        self.assertContains(report, "original comparison export is missing")
        self.assertContains(report, "Device comparison")
        export.write_bytes(b"corrupt")
        self.assertEqual(self.client.get(self.file_url("comparison", record, "json")).status_code, 409)
        report = self.client.get(self.url("inspection_review", self.inspection.id), {"revision": record.id, "history": 1})
        self.assertContains(report, "export failed integrity checks")
        self.assertEqual(export.read_bytes(), b"corrupt")

    def test_bound_metadata_hash_and_corrupt_database_report_are_rejected(self):
        result = compare_inspection(self.inspection.id)
        record = ComparisonResult.objects.get(pk=result.comparison_id)
        path = self.folder / self.inspection.metadata_path
        path.write_bytes(path.read_bytes() + b" ")
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "metadata", "download")).status_code, 409)
        ComparisonResult.objects.filter(pk=record.id).update(result_sha256="0" * 64)
        self.assertEqual(self.client.get(self.file_url("comparison", record, "json") + "?database=1").status_code, 409)

    def test_draft_cleanup_preserves_submitted_and_archived_evidence(self):
        media = self.root / "draft-media"
        with override_settings(MEDIA_ROOT=media):
            media.mkdir()
            draft = GenerationDraft.objects.create(project=self.project, device_class="Draft", admin_name="Admin")
            draft_dir = media / str(draft.id)
            draft_dir.mkdir()
            (draft_dir / "source.png").write_bytes(b"temporary")
            draft.source_image_path = f"{draft.id}/source.png"
            draft.save(update_fields=["source_image_path"])
            old = timezone.now() - timedelta(days=40)
            GenerationDraft.objects.filter(pk=draft.id).update(updated_at=old)
            InspectionDraft.objects.filter(pk=self.inspection.source_draft_id).update(updated_at=old)
            archive_project(self.project)
            result = compare_inspection(self.inspection.id)
            stored = {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
            call_command("cleanup_drafts", days=1, stdout=io.StringIO())
            self.assertFalse(GenerationDraft.objects.filter(pk=draft.id).exists())
            self.assertTrue(InspectionDraft.objects.filter(pk=self.inspection.source_draft_id).exists())
            self.assertTrue(ComparisonResult.objects.filter(pk=result.comparison_id).exists())
            self.assertEqual(stored, {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()})

    def test_fail_review_error_reports_are_accessible(self):
        failing = self.make_inspection("FAIL", case=syn.make_case(insp_spec=syn.Spec(
            upper=["-X", "-Y", "-Z", "-W"], lower=["-1", "-2", "-3"])))
        review = self.make_inspection("INCOMPLETE", case=syn.make_case(insp_spec=syn.Spec(
            upper=["-BAR1-L1", None, "-BAR1-L3", "-BAR1-L4"], lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"])))
        broken = self.make_inspection("ERROR")
        (self.folder / broken.image_path).write_bytes(b"broken")
        for record, expected in ((self.inspection, "PASS"), (failing, "FAIL"), (review, "INCOMPLETE"), (broken, "ERROR")):
            result = compare_inspection(record.id)
            self.assertEqual(result.status.value, expected)
            response = self.client.get(self.url("inspection_review", record.id), {"history": 1, "revision": result.comparison_id})
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, "Retry comparison")
        self.assertEqual(self.client.get(self.file_url("inspection", broken, "metadata")).status_code, 200)

    def test_traversal_unregistered_paths_and_cross_reference_are_rejected(self):
        other = self._create_reference(self.case, "Other")
        wrong = self.url("history_file", self.project.id, other.id, "inspection", self.inspection.id, "source", "view")
        self.assertEqual(self.client.get(wrong).status_code, 404)
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, ".env")).status_code, 404)
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "source").replace("/source/", "/..%2F..%2F.env/")).status_code, 404)
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "database")).status_code, 404)
        for path in ("../../.env", str(self.root / "secret.sqlite3"), "C:\\secret.py", "Images/../Metadata/file.json", "Images/.env"):
            Inspection.objects.filter(pk=self.inspection.id).update(source_image_path=path)
            self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "source")).status_code, 404)
        orphan = self.folder / "Images" / "orphan.png"
        orphan.write_bytes(self.case.inspection_image)
        self.assertNotContains(self.client.get(self.folder_url("images")), "orphan.png")

    def test_symlink_escape_is_rejected(self):
        source = self.folder / self.inspection.source_image_path
        outside = self.root / "outside.png"
        outside.write_bytes(source.read_bytes())
        source.unlink()
        try:
            source.symlink_to(outside)
        except OSError:
            self.skipTest("Symlink creation requires local privileges")
        self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "source")).status_code, 404)

    def test_resolved_junction_escape_is_rejected(self):
        target = self.folder / self.inspection.source_image_path
        original = Path.resolve
        def redirected(path, *args, **kwargs):
            return self.root / "outside.png" if path == target else original(path, *args, **kwargs)
        with patch.object(Path, "resolve", redirected):
            self.assertEqual(self.client.get(self.file_url("inspection", self.inspection, "source")).status_code, 404)

    def test_listing_is_bounded_and_does_not_read_images_or_run_comparison(self):
        for n in range(27):
            self.make_inspection(f"P-{n:03d}")
        with patch("webapp.services.history.open_verified", side_effect=AssertionError("file read")), \
             patch("webapp.review_views.compare_inspection", side_effect=AssertionError("comparison")), \
             patch("webapp.services.inspections.inspect_bytes", side_effect=AssertionError("AI")), \
             CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.folder_url("images"))
        self.assertEqual(response.context["page"].paginator.num_pages, 2)
        self.assertEqual(len(response.context["entries"]), 78)
        self.assertLess(len(queries), 15)
        self.assertEqual(self.client.get(self.folder_url("images"), {"page": 2}).status_code, 200)

    def test_history_gets_leave_records_and_files_unchanged(self):
        result = compare_inspection(self.inspection.id)
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        snapshot = list(Inspection.objects.values("id", "current_comparison_id", "comparison_status", "metadata"))
        with patch("webapp.review_views.compare_inspection", side_effect=AssertionError("comparison")), \
             patch("webapp.services.inspections.inspect_bytes", side_effect=AssertionError("AI")):
            self.client.get(self.directory())
            self.client.get(self.folder_url("comparisons"))
            self.client.get(self.file_url("inspection", self.inspection, "metadata"))
            self.client.get(self.url("inspection_review", self.inspection.id), {"history": 1, "revision": result.comparison_id})
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(snapshot, list(Inspection.objects.values("id", "current_comparison_id", "comparison_status", "metadata")))

    def test_device_centric_history_keeps_attempts_and_revisions_separate(self):
        other = self._create_reference(self.case, "Other device")
        second = self.make_inspection("0008-B")
        retry = self.make_inspection("0007-A", attempt=2)
        first_revision = compare_inspection(self.inspection.id)
        compare_inspection(self.inspection.id, new_revision=True)
        home = self.client.get(self.url("history"), {"project": self.project.id, "open": 1})
        devices = {item["reference"].id: item for item in home.context["devices"]}
        self.assertEqual(devices[self.reference.id]["reference"].panel_count, 2)
        self.assertEqual(devices[self.reference.id]["reference"].attempt_count, 3)
        self.assertEqual(devices[other.id]["reference"].attempt_count, 0)
        selected = self.client.get(self.url("history"), {"project": self.project.id, "reference": self.reference.id, "open": 1})
        self.assertRedirects(selected, self.directory(), fetch_redirect_response=False)
        fragment = self.client.get(self.directory(), {"fragment": 1})
        self.assertEqual({row["inspection"].id for row in fragment.context["attempt_rows"]},
                         {self.inspection.id, second.id, retry.id})
        self.assertContains(fragment, "Attempt 2")
        evidence = self.client.get(self.url("history_attempt", self.project.id, self.reference.id, self.inspection.id))
        self.assertContains(evidence, "Original source")
        self.assertContains(evidence, "Revision 1")
        self.assertContains(evidence, "Revision 2")
        self.assertContains(evidence, str(first_revision.comparison_id))
        wrong = self.url("history_attempt", self.project.id, other.id, self.inspection.id)
        self.assertEqual(self.client.get(wrong).status_code, 404)
