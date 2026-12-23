"""Offline acceptance coverage for vertical Golden Reference setup."""
import hashlib
import io
import json
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image

from tests.auth_helpers import assign_role
from tests.test_phase4_workflow import inference, mcb
from webapp.models import GenerationDraft, GoldenReference, Project, ReferenceGroup
from webapp.services import reference_groups as groups
from webapp.services.inspections import eligible_references, get_reference_binding, validate_reference, ReferenceUnavailable

pytestmark = pytest.mark.django_db(transaction=True)
CROP = {"x": 0, "y": 0, "width": 900, "height": 600}


def picture():
    image = io.BytesIO()
    Image.new("RGB", (900, 600), "#aaa").save(image, "PNG")
    return image.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ABBY_API_KEY", "offline-test-key")
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references",
                           PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=False):
        admin = get_user_model().objects.create_user(username="admin")
        inspector = get_user_model().objects.create_user(username="inspector")
        other = get_user_model().objects.create_user(username="other")
        assign_role(admin, "ADMIN")
        assign_role(inspector, "INSPECTOR")
        assign_role(other, "ADMIN")
        client = Client()
        client.force_login(admin)
        client.get(reverse("webapp:setup"))
        project = Project.objects.create(name="INLVS")
        with patch("webapp.services.reference_groups.dispatch"):
            yield client, project, admin, inspector, other


def create(client, project, vertical="Vertical 01", panel="Panel 01", key=None):
    return client.post(reverse("webapp:group_create"), {
        "project_id": str(project.pk), "panel_id": panel, "vertical_id": vertical, "admin_name": "Admin",
        "description": "Source panel", "request_key": str(key or uuid4())})


def prepare(client, group_id, name="MCB", key=None, replace=None, crop=CROP):
    data = {"device_name": name, "request_key": str(key or uuid4()), "crop": json.dumps(crop),
            "image": SimpleUploadedFile("device.png", picture(), content_type="image/png")}
    if replace:
        data["replace_id"] = str(replace)
    return client.post(reverse("webapp:group_prepare", args=[group_id]), data)


def action(client, route, pk, data=None):
    return client.post(reverse("webapp:" + route, args=[pk]), data or {})


def test_project_group_preparation_and_uniqueness(env):
    client, project, *_ = env
    response = client.post(reverse("webapp:project_create"), {"name": "Other", "description": ""})
    assert response.status_code == 200
    key = uuid4()
    first = create(client, project, " Vertical 01 ", " Panel 01 ", key)
    assert first.status_code == 200
    group = ReferenceGroup.objects.get(pk=first.json()["group_id"])
    assert (group.panel_id, group.vertical_id) == ("Panel 01", "Vertical 01")
    assert create(client, project, "Vertical 01", "Panel 01", key).json()["group_id"] == str(group.pk)
    assert create(client, project, "vertical 01", "Panel 02").status_code == 409
    with patch("webapp.services.reference_groups.inspect_hierarchical_bytes") as ai:
        key = uuid4()
        first = prepare(client, group.pk, " MCB ", key=key)
        assert first.status_code == 200, first.content
        old = first.json()["draft_id"]
        assert prepare(client, group.pk, "MCB", key=key).json()["draft_id"] == old
        assert prepare(client, group.pk, "mcb").status_code == 409
        replacement = prepare(client, group.pk, "MCB", replace=old)
        assert replacement.status_code == 200, replacement.content
        assert not GenerationDraft.objects.filter(pk=old).exists()
        page = client.get(reverse("webapp:setup"), {"group": str(group.pk)})
        assert page.status_code == 200
        assert b"reference-device-form" in page.content and b"Prepared devices" in page.content
        assert b"Generate Golden Reference" in page.content and b"PHASE 2" not in page.content
        second = prepare(client, group.pk, "Fuse").json()["draft_id"]
        assert action(client, "group_remove", group.pk, {"draft_id": second}).status_code == 200
        assert prepare(client, group.pk, "Bad", crop={**CROP, "width": 9999}).status_code == 409
        ai.assert_not_called()
    for vertical in ("Vertical 02", "Vertical 03"):
        gid = create(client, project, vertical).json()["group_id"]
        assert prepare(client, gid, "MCB").status_code == 200
    other_project = Project.objects.get(name="Other")
    assert create(client, other_project, "vertical 01").status_code == 200


def test_generation_failure_retry_and_reference_evidence(env):
    client, project, *_ = env
    group_id = create(client, project).json()["group_id"]
    ids = [prepare(client, group_id, name).json()["draft_id"] for name in ("MCB", "Fuse")]
    assert action(client, "group_generate", group_id).status_code == 200
    assert action(client, "group_generate", group_id).status_code == 200
    assert prepare(client, group_id, "Late").status_code == 409
    run = inference(mcb(), "reference")
    attempts = iter([True, False, True])
    def infer(image, filename):
        if not next(attempts):
            raise RuntimeError("offline")
        return run(image, filename)
    with patch("webapp.services.reference_groups.inspect_hierarchical_bytes", side_effect=infer) as ai:
        groups.process_device(ids[0])
        groups.process_device(ids[1])
        group = ReferenceGroup.objects.get(pk=group_id)
        assert group.state == "attention"
        good = GenerationDraft.objects.get(pk=ids[0])
        assert good.state == "submitted", good.processing_error
        ref = good.published_reference
        assert ref.reference_group_id == group.pk
        assert ref.metadata["reference_group"]["source_panel_id"] == "Panel 01"
        assert ref.metadata["reference_group"]["vertical_id"] == "Vertical 01"
        assert validate_reference(ref, project).reference == ref
        assert action(client, "group_retry", ids[0]).status_code == 409
        assert action(client, "group_retry", ids[1]).status_code == 200
        groups.process_device(ids[1])
        assert ai.call_count == 3
    group.refresh_from_db()
    assert group.state == "completed" and group.completed_at
    assert group.references.count() == 2
    assert eligible_references(project) == []
    with pytest.raises(ReferenceUnavailable):
        get_reference_binding(project.pk, ref.pk)
    status = client.get(reverse("webapp:group_status", args=[group.pk])).json()
    assert status["completed"] == status["total"] == 2
    detail = client.get(reverse("webapp:group_device_detail", args=[good.pk]))
    assert detail.status_code == 200
    assert "Structured metadata" in detail.json()["html"]
    assert "Upper ferrule" in detail.json()["html"]
    image = client.get(reverse("webapp:group_image", args=[good.pk, "annotated"]))
    assert image.status_code == 200 and image["Content-Type"] == "image/jpeg"


def test_filters_open_legacy_and_session_access(env):
    client, project, admin, inspector, other = env
    group_id = create(client, project).json()["group_id"]
    draft_id = prepare(client, group_id).json()["draft_id"]
    other_project = Project.objects.create(name="Other project")
    create(client, project, "Vertical 02")
    create(client, other_project, "Vertical 03")
    page = client.get(reverse("webapp:setup"), {"project": str(project.pk)})
    assert page.status_code == 200
    assert page.context["vertical"] == ""
    assert {label for _, label in page.context["verticals"]} == {"Vertical 01", "Vertical 02"}
    page = client.get(reverse("webapp:setup"), {"filter_project": str(project.pk), "vertical": "vertical 02"})
    assert [g.vertical_id for g in page.context["groups"]] == ["Vertical 02"]
    assert client.get(reverse("webapp:group_detail", args=[group_id])).status_code == 200
    assert client.get(reverse("webapp:group_image", args=[draft_id, "crop"])).status_code == 200
    assert client.get(reverse("webapp:draft_image", args=[draft_id, "crop"])).status_code == 404
    second_session = Client()
    second_session.force_login(admin)
    assert second_session.get(reverse("webapp:group_detail", args=[group_id])).status_code == 404
    assert action(second_session, "group_resume", group_id).status_code == 200
    assert client.get(reverse("webapp:group_image", args=[draft_id, "crop"])).status_code == 404
    assert second_session.get(reverse("webapp:group_image", args=[draft_id, "crop"])).status_code == 200
    outsider = Client()
    outsider.force_login(other)
    assert action(outsider, "group_resume", group_id).status_code == 404
    assert outsider.get(reverse("webapp:group_image", args=[draft_id, "crop"])).status_code == 404
    restricted = Client()
    restricted.force_login(inspector)
    assert restricted.get(reverse("webapp:setup")).status_code == 403
    assert create(restricted, project).status_code == 403
    assert action(restricted, "group_generate", group_id).status_code == 403
    assert restricted.get(reverse("webapp:group_image", args=[draft_id, "crop"])).status_code == 403
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(admin)
    assert create(csrf_client, project).status_code == 403


def test_tampering_and_required_review(env):
    client, project, *_ = env
    group_id = create(client, project).json()["group_id"]
    bad = prepare(client, group_id, "Bad").json()["draft_id"]
    good = prepare(client, group_id, "Good").json()["draft_id"]
    assert action(client, "group_generate", group_id).status_code == 200
    draft = GenerationDraft.objects.get(pk=bad)
    from webapp.services.storage import draft_file
    draft_file(draft, draft.crop_image_path).write_bytes(b"tampered")
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True), patch(
            "webapp.services.reference_groups.inspect_hierarchical_bytes", side_effect=inference(mcb(), "review")) as ai:
        groups.process_device(bad)
        groups.process_device(good)
        assert ai.call_count == 1
    draft.refresh_from_db()
    assert draft.state == "failed"
    assert action(client, "group_retry", bad).status_code == 409
    good_draft = GenerationDraft.objects.get(pk=good)
    assert good_draft.state == "attention" and not good_draft.published_reference_id
    detail = client.get(reverse("webapp:group_device_detail", args=[good]))
    assert detail.status_code == 200
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True):
        response = client.post(reverse("webapp:group_publish", args=[good]), json.dumps({"revision": good_draft.revision}),
                               content_type="application/json")
    assert response.status_code == 422, response.content
    assert not GoldenReference.objects.filter(reference_group_id=group_id).exists()

def test_inline_review_correction_and_signed_publication(env):
    client, project, _, _, other = env
    group_id = create(client, project).json()["group_id"]
    draft_id = prepare(client, group_id).json()["draft_id"]
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True), patch(
            "webapp.services.reference_groups.inspect_hierarchical_bytes", side_effect=inference(mcb(), "review")) as ai:
        assert action(client, "group_generate", group_id).status_code == 200
        groups.process_device(draft_id)
        draft = GenerationDraft.objects.get(pk=draft_id)
        detail_url = reverse("webapp:group_device_detail", args=[draft_id])
        detail = client.get(detail_url).json()["html"]
        assert "data-wiring-token" in detail and "data-reference-edit" in detail
        from webapp.services.phase5 import approval_proposal
        token = approval_proposal(draft.perception, groups.image_bytes(draft), draft=draft)["token"]
        target = draft.perception["devices"][0]["upper"][0]["obs_id"]
        payload = {"revision": draft.revision, "edits": {target: {"text": "-FCM10-99", "status": "ok"}}}
        response = client.post(reverse("webapp:group_correct", args=[draft_id]), json.dumps(payload),
                               content_type="application/json")
        assert response.status_code == 200, response.content
        draft.refresh_from_db()
        assert draft.revision == 2 and draft.corrections
        assert draft.processing_error.startswith("wiring_approval_pending:")
        def publish(token):
            return client.post(reverse("webapp:group_publish", args=[draft_id]), json.dumps({
                "revision": draft.revision, "wiring_approval": {"token": token, "image_reviewed": True}}),
                content_type="application/json")
        assert publish(token).status_code == 422
        draft.refresh_from_db()
        assert draft.processing_error.startswith("reference_validation:")
        token = approval_proposal(draft.perception, groups.image_bytes(draft), draft=draft)["token"]
        response = publish(token)
        assert response.status_code == 200, response.content
        assert publish(token).status_code == 200
        ai.assert_called_once()
    draft.refresh_from_db()
    assert draft.state == "submitted" and draft.published_reference_id
    assert draft.published_reference.metadata["phase5"]["wiring_signature"]["signature_sha256"]
    assert ReferenceGroup.objects.get(pk=group_id).state == "completed"
    viewer = Client()
    viewer.force_login(other)
    assert viewer.get(detail_url).status_code == 200
    assert viewer.get(reverse("webapp:group_image", args=[draft_id, "annotated"])).status_code == 200
    assert action(viewer, "group_retry", draft_id).status_code == 404


def test_legacy_reference_remains_ungrouped_and_selectable(env):
    from tests.test_phase4_workflow import create_reference
    client, project, admin, inspector, _ = env
    reference = create_reference((client, project, admin, inspector), mcb(), verified=False)
    assert reference.reference_group_id is None
    assert get_reference_binding(project.pk, reference.pk).reference == reference
    assert [r["reference_id"] for r in eligible_references(project)] == [str(reference.pk)]
    page = client.get(reverse("webapp:setup"))
    assert b"Legacy references" in page.content
    assert client.get(reverse("webapp:reference_detail", args=[reference.pk])).status_code == 200

def test_claims_and_interrupted_publication_do_not_repeat_inference(env):
    from datetime import timedelta
    from django.utils import timezone
    client, project, *_ = env
    group_id = create(client, project).json()["group_id"]
    draft_id = prepare(client, group_id).json()["draft_id"]
    review_id = prepare(client, group_id, "Review").json()["draft_id"]
    action(client, "group_generate", group_id)
    token = uuid4()
    GenerationDraft.objects.filter(pk=draft_id).update(state="processing", claim_token=token,
        claim_until=timezone.now() + timedelta(minutes=1))
    with patch("webapp.services.reference_groups.inspect_hierarchical_bytes",
               side_effect=inference(mcb(), "claimed")) as ai:
        groups.process_device(draft_id)
        ai.assert_not_called()
        GenerationDraft.objects.filter(pk=draft_id).update(claim_until=timezone.now() - timedelta(seconds=1))
        groups.process_device(draft_id)
        groups.process_device(draft_id)
        ai.assert_called_once()
    draft = GenerationDraft.objects.get(pk=draft_id)
    assert draft.state == "submitted"
    # An interrupted publication with retained perception is recovered for review.
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True), patch(
            "webapp.services.reference_groups.inspect_hierarchical_bytes", side_effect=inference(mcb(), "review")):
        groups.process_device(review_id)
    GenerationDraft.objects.filter(pk=review_id).update(state="submitting", claim_token=uuid4(),
        claim_until=timezone.now() - timedelta(seconds=1))
    ReferenceGroup.objects.filter(pk=group_id).update(state="processing", completed_at=None)
    groups.refresh_state(group_id)
    draft = GenerationDraft.objects.get(pk=review_id)
    assert draft.state == "attention" and draft.perception and not draft.claim_token
    assert ReferenceGroup.objects.get(pk=group_id).state == "attention"
