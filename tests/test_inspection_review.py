"""Phase 5 read-only review, navigation and security tests using synthetic evidence."""
import json
import shutil
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta

from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.test.utils import CaptureQueriesContext
from django.db import connection

from comparison_engine import synthetic as syn
from tests.comparison import test_comparison_integration as fixtures
from webapp.models import ComparisonResult, Inspection, Project
from webapp.services.comparison import compare_inspection
from webapp.services.review import result_listing
from webapp.services.review_presentation import report_presentation


class InspectionReviewTests(TestCase):
    _class_folder = fixtures.ComparisonIntegrationTests._class_folder
    _create_reference = fixtures.ComparisonIntegrationTests._create_reference
    _create_inspection = fixtures.ComparisonIntegrationTests._create_inspection

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="panelsight-p5-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings_override = override_settings(REFERENCE_ROOT=self.root)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.project = Project.objects.create(name="Integration Project")
        self.case = syn.make_case()
        self.reference = self._create_reference(self.case)
        self.inspection = self._create_inspection(self.case, self.reference, panel_id="0007-A")
        self.list_url = reverse("webapp:inspection_results")
        self.detail_url = reverse("webapp:inspection_review", args=[self.inspection.id])

    def filters(self, **kwargs):
        return {"project": str(self.project.id), "panel": "0007-A", "reference": str(self.reference.id), **kwargs}

    def test_pending_and_pass_are_reviewable_without_ai(self):
        with patch("webapp.services.inspections.run_inspection", side_effect=AssertionError("AI called")), \
             patch("webapp.review_views.compare_inspection", side_effect=AssertionError("comparison called")):
            pending = self.client.get(self.detail_url)
            self.assertContains(pending, "not yet available")
            self.assertContains(pending, "Retry comparison")
            self.assertContains(self.client.get(self.list_url, self.filters()), "Inspection Results")
        compare_inspection(self.inspection.id)
        with patch("webapp.review_views.compare_inspection", side_effect=AssertionError("comparison called")):
            response = self.client.get(self.detail_url, self.filters())
        self.assertContains(response, "Device comparison")
        self.assertContains(response, "Upper row")
        self.assertContains(response, "Lower row")
        self.assertContains(response, "No confirmed defects")
        self.assertContains(response, "Golden Reference")
        self.assertContains(response, "Inspected device")
        self.assertContains(response, "MATCH")
        self.assertNotContains(response, "Retry comparison")

    def test_latest_attempt_before_status_and_recomparison(self):
        first = compare_inspection(self.inspection.id)
        failing = self._create_inspection(
            syn.make_case(insp_spec=syn.Spec(upper=["-X", "-Y", "-Z", "-W"], lower=["-1", "-2", "-3"])),
            self.reference, attempt=2, panel_id="0007-A")
        self.assertEqual(compare_inspection(failing.id).status.value, "FAIL")
        compare_inspection(self.inspection.id, new_revision=True)
        query, summary, _ = result_listing(self.project, self.reference, status="PASS")
        self.assertEqual(list(query), [])
        self.assertEqual(summary["total"], 0)
        query, summary, _ = result_listing(self.project, self.reference, status="PASS", attempts="all")
        self.assertEqual([r.id for r in query], [self.inspection.id])
        response = self.client.get(reverse("webapp:inspection_review", args=[failing.id]), self.filters())
        self.assertContains(response, "Attempt 1")
        self.assertContains(response, "Confirmed defects")
        self.assertContains(response, "box-defect")
        old = self.client.get(self.detail_url, {**self.filters(), "revision": first.comparison_id})
        self.assertContains(old, "Historical comparison revision 1")

    def test_project_class_validation_and_archives(self):
        other = Project.objects.create(name="Other")
        ref = self._create_reference(self.case, "Other class")
        ref.project = other
        ref.save(update_fields=["project"])
        self.assertEqual(self.client.get(self.list_url, self.filters(reference=str(ref.id))).status_code, 400)
        self.project.is_archived = True
        self.project.save(update_fields=["is_archived"])
        self.assertEqual(self.client.get(self.list_url, self.filters()).status_code, 400)
        self.assertContains(self.client.get(self.detail_url), "Archived project")

    def test_report_integrity_and_relationship_are_not_trusted(self):
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        record = self.inspection.current_comparison
        ComparisonResult.objects.filter(pk=record.id).update(result={**record.result, "status_reason": "tampered"})
        response = self.client.get(self.list_url, self.filters())
        self.assertContains(response, "Report unavailable")
        self.assertNotContains(response, 'tone-pass">Pass')
        self.assertContains(self.client.get(self.detail_url), "unavailable or inconsistent")
        other = self._create_inspection(self.case, self.reference, attempt=2, panel_id="OTHER")
        other_result = compare_inspection(other.id)
        self.assertEqual(self.client.get(self.detail_url, {"revision": other_result.comparison_id}).status_code, 404)
        self.assertEqual(self.client.get(self.detail_url, {"revision": "invalid"}).status_code, 404)
        Inspection.objects.filter(pk=self.inspection.id).update(current_comparison_id=other_result.comparison_id)
        self.assertContains(self.client.get(self.list_url, self.filters()), "Report unavailable")

    def test_missing_report_and_images_are_qualified_and_never_rewritten(self):
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        record = self.inspection.current_comparison
        folder = self._class_folder(self.reference.id)
        (folder / record.result_path).write_bytes(b"corrupt")
        self.assertContains(self.client.get(self.list_url, self.filters()), "Report unavailable")
        self.assertEqual((folder / record.result_path).read_bytes(), b"corrupt")
        (folder / self.inspection.image_path).write_bytes(b"corrupt")
        image_url = reverse("webapp:inspection_review_image", args=[self.inspection.id, "inspection"])
        self.assertEqual(self.client.get(image_url).status_code, 409)
        self.assertContains(self.client.get(self.detail_url), "failed integrity checks")
        reference_url = reverse("webapp:inspection_review_image", args=[self.inspection.id, "reference"])
        self.assertEqual(self.client.get(reference_url).status_code, 200)

    def test_retry_requires_post_and_csrf_and_is_idempotent(self):
        retry = reverse("webapp:inspection_retry", args=[self.inspection.id])
        self.assertEqual(self.client.get(retry).status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(retry).status_code, 403)
        self.assertEqual(self.client.post(retry).status_code, 302)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 1)
        self.assertEqual(self.client.post(retry).status_code, 409)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 1)

    def test_filters_preserve_panel_text_and_navigation(self):
        compare_inspection(self.inspection.id)
        response = self.client.get(self.list_url, self.filters())
        self.assertEqual([r["status"] for r in response.context["rows"]], ["PASS"])
        self.assertNotContains(response, 'aria-label="Filtered inspection summary"')
        detail = self.client.get(self.detail_url, self.filters())
        self.assertIn("panel=0007-A", detail.context["back_query"])
        self.assertNotIn("attempts=", detail.context["back_query"])
        self.assertNotIn("status=", detail.context["back_query"])
        self.assertEqual(self.client.get(self.list_url, self.filters(panel="0007-B")).status_code, 400)

    def test_localization_uses_stored_roles_and_preserves_swap_links(self):
        case = syn.make_case(insp_spec=syn.Spec(upper=["-BAR1-L2", "-BAR1-L1", "-BAR1-L3", "-BAR1-L4"],
                                                lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"]))
        other = self._create_inspection(case, self.reference, attempt=2, panel_id="SWAP")
        result = compare_inspection(other.id)
        presentation = report_presentation(result)
        self.assertTrue(presentation["boxes"]["reference"])
        self.assertTrue(all(b["tone"] in ("pass", "defect") for b in presentation["boxes"]["reference"]))
        self.assertTrue(any(b["tone"] == "defect" for b in presentation["boxes"]["reference"]))
        self.assertTrue(any(b["tone"] == "defect" for b in presentation["boxes"]["inspection"]))
        duplicate = next(b for b in result.localization if b.image_role == "inspection")
        repeated = result.model_copy(update={"localization": [*result.localization, duplicate]})
        self.assertEqual(len(report_presentation(repeated)["boxes"]["inspection"]),
                         len(presentation["boxes"]["inspection"]))
        response = self.client.get(reverse("webapp:inspection_review", args=[other.id]))
        self.assertContains(response, "Swapped ferrules")
        self.assertContains(response, "Affected positions · Upper 01, Upper 02")
        self.assertContains(response, "data-select-issue")

    def test_invalid_uuid_paths_and_escaped_ocr(self):
        compare_inspection(self.inspection.id)
        self.assertEqual(self.client.get(f"/results/{uuid.uuid4()}/").status_code, 404)
        self.assertEqual(self.client.get(reverse("webapp:inspection_review_image", args=[self.inspection.id, "source"])).status_code, 404)
        Inspection.objects.filter(pk=self.inspection.id).update(panel_id="<script>alert(1)</script>")
        response = self.client.get(self.detail_url)
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_image_response_is_exact_canonical_and_no_store(self):
        compare_inspection(self.inspection.id)
        url = reverse("webapp:inspection_review_image", args=[self.inspection.id, "inspection"])
        response = self.client.get(url)
        self.assertEqual(response.content, self.case.inspection_image)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_original_image_access_verifies_registered_source(self):
        compare_inspection(self.inspection.id)
        detail = self.client.get(self.detail_url)
        self.assertContains(detail, "Open original")
        self.assertContains(detail, "Open crop")
        for role, expected in (("reference", self.case.reference_image), ("inspection", self.case.inspection_image)):
            url = reverse("webapp:inspection_review_image", args=[self.inspection.id, role])
            response = self.client.get(url, {"original": "1"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), expected)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            response.close()
        folder = self._class_folder(self.reference.id)
        (folder / self.inspection.source_image_path).write_bytes(b"corrupt")
        url = reverse("webapp:inspection_review_image", args=[self.inspection.id, "inspection"])
        self.assertEqual(self.client.get(url, {"original": "1"}).status_code, 409)

    def test_priority_summary_and_status_filter_include_distinct_attention_states(self):
        compare_inspection(self.inspection.id)
        fail = self._create_inspection(
            syn.make_case(insp_spec=syn.Spec(upper=["-X", "-Y", "-Z", "-W"], lower=["-1", "-2", "-3"])),
            self.reference, attempt=2, panel_id="0007-A")
        review = self._create_inspection(
            syn.make_case(insp_spec=syn.Spec(upper=["-BAR1-L1", None, "-BAR1-L3", "-BAR1-L4"],
                                             lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"])),
            self.reference, attempt=3, panel_id="0007-A")
        error = self._create_inspection(self.case, self.reference, attempt=4, panel_id="0007-A")
        pending = self._create_inspection(self.case, self.reference, attempt=5, panel_id="0007-A")
        compare_inspection(fail.id)
        compare_inspection(review.id)
        Inspection.objects.filter(pk=error.id).update(comparison_status="ERROR")
        response = self.client.get(self.list_url, self.filters())
        self.assertEqual(response.context["page"].paginator.count, 1)
        statuses = [row["status"] for row in response.context["rows"]]
        self.assertEqual(statuses, ["PENDING_COMPARISON"])
        filtered, summary, _ = result_listing(self.project, self.reference, status="INCOMPLETE", attempts="all")
        self.assertEqual(summary["total"], 1)
        self.assertEqual(filtered.first().id, review.id)
        detail = self.client.get(reverse("webapp:inspection_review", args=[review.id]))
        self.assertNotContains(detail, "box-review")
        self.assertContains(detail, "Recapture required")
        self.assertContains(self.client.get(reverse("webapp:inspection_review", args=[error.id])), "Retry comparison")
        self.assertContains(self.client.get(reverse("webapp:inspection_review", args=[pending.id])), "not yet available")

    def test_global_order_precedes_pagination_without_loading_images_or_n_plus_one(self):
        now = timezone.now()
        for n in range(26):
            self._create_inspection(self.case, self.reference, attempt=n + 2, panel_id="0007-A")
        second = self._create_reference(self.case, "Second device")
        fail = self._create_inspection(
            syn.make_case(insp_spec=syn.Spec(upper=["-X", "-Y", "-Z", "-W"], lower=["-1", "-2", "-3"])),
            second, attempt=1, panel_id="0007-A")
        compare_inspection(fail.id)
        Inspection.objects.filter(pk=fail.id).update(submitted_at=now - timedelta(days=2))
        with patch("webapp.review_views.PAGE_SIZE", 1), \
             patch("webapp.review_views.review_images", side_effect=AssertionError("loaded images")), \
             CaptureQueriesContext(connection) as queries:
            first = self.client.get(self.list_url, {"project": self.project.id, "panel": "0007-A"})
        self.assertEqual(first.context["rows"][0]["inspection"].id, fail.id)
        self.assertEqual(len(first.context["rows"]), 1)
        self.assertLess(len(queries), 20)
        with patch("webapp.review_views.PAGE_SIZE", 1):
            page = self.client.get(self.list_url, {"project": self.project.id, "panel": "0007-A", "page": "2"})
        self.assertEqual(len(page.context["rows"]), 1)
        self.assertEqual(page.context["page"].paginator.count, 2)

    def test_status_order_uses_timestamp_within_priority(self):
        newer = self._create_inspection(self.case, self.reference, attempt=2, panel_id="0007-A")
        now = timezone.now()
        Inspection.objects.filter(pk=self.inspection.id).update(submitted_at=now - timedelta(days=1))
        Inspection.objects.filter(pk=newer.id).update(submitted_at=now)
        response = self.client.get(self.list_url, self.filters())
        self.assertEqual([r["inspection"].id for r in response.context["rows"]], [newer.id])
        history, _, _ = result_listing(self.project, self.reference, panel="0007-A", attempts="all")
        self.assertEqual([r.id for r in history], [newer.id, self.inspection.id])

    def test_no_projects_and_no_references_have_empty_states(self):
        empty = Project.objects.create(name="Empty")
        response = self.client.get(self.list_url, {"project": str(empty.id)})
        self.assertContains(response, "Select a project and panel")
        self.project.is_archived = empty.is_archived = True
        self.project.save(update_fields=["is_archived"])
        empty.save(update_fields=["is_archived"])
        self.assertContains(self.client.get(self.list_url), "Select a project and panel")

    def test_invalid_comparison_file_path_never_serves_or_changes_evidence(self):
        compare_inspection(self.inspection.id)
        self.inspection.refresh_from_db()
        ComparisonResult.objects.filter(pk=self.inspection.current_comparison_id).update(result_path="../../outside.json")
        self.assertContains(self.client.get(self.list_url, self.filters()), "Report unavailable")
        image = reverse("webapp:inspection_review_image", args=[self.inspection.id, "inspection"])
        self.assertEqual(self.client.get(image, {"revision": str(self.inspection.current_comparison_id)}).status_code, 400)

    def test_status_mismatch_is_error_and_cannot_be_filtered_as_pass(self):
        compare_inspection(self.inspection.id)
        Inspection.objects.filter(pk=self.inspection.id).update(comparison_status="FAIL")
        for status, count in (("PASS", 0), ("FAIL", 0), ("ERROR", 1)):
            _, summary, _ = result_listing(self.project, self.reference, status=status, attempts="all")
            self.assertEqual(summary["total"], count)
        self.assertEqual(self.client.get(self.list_url, self.filters()).context["rows"][0]["status"], "REPORT_UNAVAILABLE")
        self.assertContains(self.client.get(self.detail_url), "unavailable or inconsistent")

    def test_latest_is_scoped_to_project_and_exact_reference(self):
        compare_inspection(self.inspection.id)
        second_class = self._create_reference(self.case, "Other class")
        second = self._create_inspection(self.case, second_class, panel_id="0007-A",
                                         mutate=lambda m: m["device_class"].update(name="Other class"))
        project = self.project
        self.project = Project.objects.create(name="Other project")
        other_project = self.project
        other_reference = self._create_reference(self.case)
        other = self._create_inspection(self.case, other_reference, panel_id="0007-A")
        self.project = project
        query, summary, _ = result_listing(project)
        self.assertEqual({r.id for r in query}, {self.inspection.id, second.id})
        self.assertEqual(summary["total"], 2)
        query, _, _ = result_listing(other_project)
        self.assertEqual([r.id for r in query], [other.id])
        self.assertEqual(self.client.get(self.list_url, self.filters(reference=str(other_reference.id))).status_code, 400)

    def test_extra_observation_and_mixed_findings_use_stored_localizations(self):
        extra = syn.make_case(insp_spec=syn.Spec(
            upper=["-BAR1-L1", "-BAR1-L2", "-BAR1-L3", "-BAR1-L4", "EXTRA"],
            lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"], slots_upper=4))
        inspection = self._create_inspection(extra, self.reference, panel_id="EXTRA")
        report = compare_inspection(inspection.id)
        self.assertEqual(report.unmatched_observations[0].status, "EXTRA_FERRULE")
        response = self.client.get(reverse("webapp:inspection_review", args=[inspection.id]))
        self.assertNotContains(response, "Pixels ")
        self.assertContains(response, "EXTRA")
        self.assertContains(response, "box-defect")
        mixed = syn.make_case(insp_spec=syn.Spec(upper=["-WRONG", None, "-BAR1-L3", "-BAR1-L4"],
                                                lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"]))
        inspection = self._create_inspection(mixed, self.reference, panel_id="MIXED")
        report = compare_inspection(inspection.id)
        self.assertTrue(report.defects and report.incomplete_issues)
        response = self.client.get(reverse("webapp:inspection_review", args=[inspection.id]))
        self.assertContains(response, "box-defect")
        self.assertNotContains(response, "box-review")
        defect = next(i for i in report.localization if i.image_role == "inspection" and i.color_role == "defect")
        attention = defect.model_copy(update={"color_role": "review"})
        overlap = attention.model_copy(update={"box_px": defect.box_px})
        combined = report.model_copy(update={"localization": [*report.localization, overlap]})
        self.assertFalse(any(box["mixed"] for box in report_presentation(combined)["boxes"]["inspection"]))

    def test_stored_ocr_is_escaped_and_evidence_columns_are_checked(self):
        case = syn.make_case(insp_spec=syn.Spec(upper=["<script>alert(1)</script>", "-BAR1-L2", "-BAR1-L3", "-BAR1-L4"],
                                               lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"]))
        inspection = self._create_inspection(case, self.reference, panel_id="OCR")
        compare_inspection(inspection.id)
        url = reverse("webapp:inspection_review", args=[inspection.id])
        response = self.client.get(url)
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")
        inspection.refresh_from_db()
        ComparisonResult.objects.filter(pk=inspection.current_comparison_id).update(inspection_evidence_sha256="invalid")
        self.assertContains(self.client.get(url), "unavailable or inconsistent")
        self.assertContains(self.client.get(self.list_url, self.filters(panel="OCR")), "Report unavailable")

    def test_panel_options_are_exact_scoped_and_show_latest_physical_attempt(self):
        other_ref = self._create_reference(self.case, "Other device")
        other = self._create_inspection(self.case, other_ref, panel_id="OTHER-PANEL")
        again = self._create_inspection(self.case, self.reference, attempt=2, panel_id="0007-A")
        options = reverse("webapp:result_options", args=[self.project.id])
        self.assertEqual(self.client.get(options).json()["panels"], ["0007-A", "OTHER-PANEL"])
        refs = self.client.get(options, {"panel": "0007-A"}).json()["references"]
        self.assertEqual([r["id"] for r in refs], [str(self.reference.id)])
        self.assertEqual(self.client.get(self.list_url, self.filters(reference=str(other_ref.id))).status_code, 400)
        self.assertEqual(self.client.get(self.list_url, self.filters(panel="0007")).status_code, 400)
        response = self.client.get(self.list_url, {"project": self.project.id, "panel": "0007-A"})
        self.assertEqual({r["inspection"].id for r in response.context["rows"]}, {again.id})
        self.assertNotContains(response, "Comparison status</label>")
        self.assertNotContains(response, "Attempt view</label>")
        self.assertNotContains(response, "Filtered inspection summary")
        self.assertNotIn(other.id, {r["inspection"].id for r in response.context["rows"]})

    @override_settings(PANELSIGHT_REQUIRE_AUTH=True)
    def test_associate_options_and_legacy_reports_are_ownership_scoped(self):
        from django.contrib.auth import get_user_model
        from webapp.models import ProjectAccess
        user = get_user_model().objects.create_user(username="owner")
        stranger = get_user_model().objects.create_user(username="other")
        ProjectAccess.objects.create(project=self.project, user=user, role=ProjectAccess.Role.ASSOCIATE)
        Inspection.objects.filter(pk=self.inspection.id).update(submitted_by=user)
        other = self._create_inspection(self.case, self.reference, panel_id="PRIVATE")
        Inspection.objects.filter(pk=other.id).update(submitted_by=stranger)
        self.client.force_login(user)
        options = self.client.get(reverse("webapp:result_options", args=[self.project.id])).json()
        self.assertEqual(options["panels"], ["0007-A"])
        self.assertEqual(self.client.get(self.list_url, self.filters(panel="PRIVATE")).status_code, 400)
        self.assertEqual(self.client.get(self.detail_url).status_code, 200)
        self.assertEqual(self.client.get(reverse("webapp:inspection_review", args=[other.id])).status_code, 404)

    def test_sidebar_and_historical_revision_are_read_only(self):
        first = compare_inspection(self.inspection.id)
        compare_inspection(self.inspection.id, new_revision=True)
        self.inspection.refresh_from_db()
        current = self.inspection.current_comparison_id
        response = self.client.get(self.detail_url, {"revision": first.comparison_id})
        self.assertContains(response, 'aria-current="page"><span class="nav-icon">03</span>')
        self.assertContains(response, "Historical comparison revision 1")
        self.assertContains(response, 'aria-label="Inspection History"')
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.current_comparison_id, current)
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)

    def test_persisted_processing_error_is_reviewable_and_retry_is_explicit(self):
        folder = self._class_folder(self.reference.id)
        image = folder / self.inspection.image_path
        original = image.read_bytes()
        image.write_bytes(b"damaged")
        report = compare_inspection(self.inspection.id)
        self.assertEqual(report.status.value, "ERROR")
        with patch("webapp.review_views.compare_inspection", side_effect=AssertionError("comparison called")):
            response = self.client.get(self.detail_url)
            self.assertContains(response, "Retry")
            self.assertContains(response, "Retry comparison")
        image.write_bytes(original)
        retry = reverse("webapp:inspection_retry", args=[self.inspection.id])
        self.assertEqual(self.client.post(retry).status_code, 302)
        self.inspection.refresh_from_db()
        self.assertEqual(self.inspection.comparison_status, "PASS")
        self.assertEqual(ComparisonResult.objects.filter(inspection=self.inspection).count(), 2)
