import json
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from tests.test_phase4_workflow import groups, inference, picture, post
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
