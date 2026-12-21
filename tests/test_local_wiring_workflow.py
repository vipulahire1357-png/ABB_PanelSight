import json
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from tests.test_phase4_workflow import groups, inference, inspect, picture, post
from webapp.models import GenerationDraft, GoldenReference, Project


@pytest.mark.django_db(transaction=True)
def test_local_generate_renders_and_submits_signed_wiring(tmp_path, caplog):
    with override_settings(PANELSIGHT_REQUIRE_AUTH=False, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True,
                           MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        project = Project.objects.create(name="Local project")
        client = Client()
        client.get(reverse("webapp:setup"))
        fields = {"project_id": str(project.id), "device_name": "Assembly", "admin_name": "Operator",
                  "description": "", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
                  "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")}
        with patch("webapp.views.inspect_bytes", side_effect=inference(groups(), "local-reference")):
            generated = client.post(reverse("webapp:generate"), fields)
        assert generated.status_code == 200, generated.content
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        assert draft.state == "ready"
        page = client.get(reverse("webapp:setup"))
        assert page.status_code == 200
        proposal = page.context.get("wiring_proposal")
        assert proposal and proposal["token"], "Ready local draft must render a signed wiring proposal"
        assert b'data-wiring-token' in page.content and b'data-wiring-required' in page.content
        assert page.content.count(b'data-reference-image-review') == 1
        assert page.content.count(b'type="checkbox"') == 1
        with patch("webapp.services.phase5.approval_proposal", side_effect=ValueError("invalid evidence")):
            failed = client.get(reverse("webapp:setup"))
        assert b"data-wiring-error" in failed.content
        assert b"data-wiring-token" not in failed.content
        assert "wiring proposal (ValueError)" in caplog.text
        submitted = post(client, "submit", [draft.id], {"wiring_approval": {
            "token": proposal["token"], "image_reviewed": True, "ownership_decisions": []}})
        assert submitted.status_code == 200, submitted.content
        reference = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        signature = reference.metadata["phase5"]["wiring_signature"]
        assert signature["signature_sha256"]
        assert signature["approval"]["approved_by"] == "Local operator (unauthenticated)"


def test_local_reviewer_is_unavailable_when_authentication_is_required():
    from django.contrib.auth.models import AnonymousUser
    from webapp.services.phase4 import project_admin, review_actor
    with override_settings(PANELSIGHT_REQUIRE_AUTH=True):
        assert not project_admin(AnonymousUser(), None)
        with pytest.raises(PermissionError):
            review_actor(AnonymousUser())


def test_image_review_cannot_resolve_uncertain_rows_or_override_proposal():
    from hierarchical_comparison.approval import approval_from_image_review
    proposal = {"devices": [{"device_key": "D01", "device_obs_id": "D01", "rows": [
        {"row": "upper", "reference_row_visibility": "uncertain", "proposed_completeness": None}]}]}
    payload = {"wiring_approval": {"token": "signed", "image_reviewed": True}}
    with pytest.raises(ValueError, match="Resolve the upper row"):
        approval_from_image_review(payload, proposal, approved_by="operator", approved_at="now")
    payload["wiring_approval"]["rows"] = [{"device_obs_id": "D01", "row": "upper", "completeness": "empty"}]
    with pytest.raises(ValueError, match="Unexpected wiring review fields"):
        approval_from_image_review(payload, proposal, approved_by="operator", approved_at="now")


def make_draft(client, project, specs):
    fields = {"project_id": str(project.id), "device_name": "Assembly", "admin_name": "Operator",
              "description": "", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")}
    with patch("webapp.views.inspect_bytes", side_effect=inference(specs, "reference")):
        response = client.post(reverse("webapp:generate"), fields)
    assert response.status_code == 200, response.content
    draft = GenerationDraft.objects.get(pk=response.json()["draft_id"])
    page = client.get(reverse("webapp:setup"))
    assert page.context["wiring_proposal"]["token"]
    assert page.content.count(b'type="checkbox"') == 1
    assert b"data-wiring-owner" not in page.content
    assert b"edit-status" not in page.content
    assert b"Terminal configuration review" not in page.content
    return draft, page.context["wiring_proposal"]


@pytest.mark.django_db(transaction=True)
def test_grouped_reference_submits_without_device_row_selections(tmp_path):
    with override_settings(PANELSIGHT_REQUIRE_AUTH=False, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True,
                           PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None,
                           MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        project = Project.objects.create(name="Grouped devices")
        client = Client()
        client.get(reverse("webapp:setup"))
        specs = [replace(d, boundary="ambiguous") for d in groups()]
        draft, proposal = make_draft(client, project, specs)
        # Phase 2 retains uncertainty about the boundary, while the provider explicitly groups each ferrule.
        assert [r["count"] for d in proposal["devices"] for r in d["rows"]] == [2] * 6
        declined = post(client, "submit", [draft.id], {"wiring_approval": {
            "token": proposal["token"], "image_reviewed": False}})
        assert declined.status_code == 422
        response = post(client, "submit", [draft.id], {"wiring_approval": {
            "token": proposal["token"], "image_reviewed": True}})
        assert response.status_code == 200, response.content
        sig = GoldenReference.objects.get(pk=response.json()["reference_id"]).metadata["phase5"]["wiring_signature"]
        ferrules = [f for d in sig["devices"] for row in (d["upper"], d["lower"])
                    for pos in row["positions"] for f in pos["ferrules"]]
        assert len(ferrules) == 12
        assert {f["association_basis"] for f in ferrules} == {"provider_grouped"}
        assert sig["approval"]["ownership_decisions"] == []


@pytest.mark.django_db(transaction=True)
def test_conflicting_row_and_unreadable_ocr_are_saved_as_unresolved(tmp_path):
    from webapp.models import ComparisonResult
    from webapp.services.reporting import parse_report

    with override_settings(PANELSIGHT_REQUIRE_AUTH=False, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True,
                           PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None,
                           MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        project = Project.objects.create(name="Uncertain devices")
        client = Client()
        client.get(reverse("webapp:setup"))
        specs = groups()
        specs[0] = replace(specs[0], rows=("empty", "empty"))
        specs[1] = replace(specs[1], upper=(replace(specs[1].upper[0], text=None, status="unreadable"),
                                           *specs[1].upper[1:]))
        draft, proposal = make_draft(client, project, specs)
        response = post(client, "submit", [draft.id], {"wiring_approval": {
            "token": proposal["token"], "image_reviewed": True}})
        assert response.status_code == 200, response.content
        ref = GoldenReference.objects.get(pk=response.json()["reference_id"])
        sig = ref.metadata["phase5"]["wiring_signature"]
        assert sig["approval"]["completeness_confirmed"] is False
        assert sig["devices"][0]["upper"]["completeness"] == "unresolved"
        assert sig["devices"][1]["upper"]["completeness"] == "unresolved"
        assert sig["unassigned_reference_observations"]
        inspection = inspect((client, project, None, None), ref, groups())
        report = parse_report(ComparisonResult.objects.get(inspection=inspection).result)
        assert report.status.value == "INCOMPLETE", report.status_reason
        assert report.wiring[0].upper.path == "not_compared"
        assert report.wiring[0].upper.status == "INCOMPLETE"


@pytest.mark.django_db(transaction=True)
def test_correction_refreshes_signed_proposal_for_same_click_submission(tmp_path):
    with override_settings(PANELSIGHT_REQUIRE_AUTH=False, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True,
                           MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        project = Project.objects.create(name="Corrected devices")
        client = Client()
        client.get(reverse("webapp:setup"))
        draft, proposal = make_draft(client, project, groups())
        corrected = post(client, "correct", [draft.id], {"revision": draft.revision,
            "edits": {"D01-U01": {"text": "-X1-99", "status": "ok"}}, "refresh_wiring_token": True})
        assert corrected.status_code == 200, corrected.content
        stale = post(client, "submit", [draft.id], {"wiring_approval": {
            "token": proposal["token"], "image_reviewed": True}})
        assert stale.status_code == 422
        response = post(client, "submit", [draft.id], {"wiring_approval": {
            "token": corrected.json()["wiring_token"], "image_reviewed": True}})
        assert response.status_code == 200, response.content
        ref = GoldenReference.objects.get(pk=response.json()["reference_id"])
        assert ref.metadata["phase5"]["wiring_signature"]["devices"][0]["upper"]["positions"][0]["ferrules"][0]["text"] == "-X1-99"
