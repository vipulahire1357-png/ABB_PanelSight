from tests.auth_helpers import admin_client
import io
from pathlib import Path
from unittest.mock import patch
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.test.utils import override_settings
from PIL import Image
import pytest
from webapp.models import GenerationDraft, GoldenReference, Project
from webapp.services.perception import crop_png
from inspection_engine.schemas import PerceptionResult
from uuid import uuid4

def sample_perception():
    return PerceptionResult.model_validate({
        "inspection_id": "a" * 32, "timestamp": "2026-12-15T00:00:00+00:00", "status": "NEEDS_REVIEW",
        "device": {"name": "MCCB", "status": "ok", "box_px": [5, 5, 95, 95], "box_valid": True},
        "device_id": {"obs_id": "DEVICE_ID", "kind": "device_id", "text": "ID-1", "status": "ok", "box_px": [10, 10, 30, 20], "box_valid": True},
        "upper": [{"obs_id": "U01", "kind": "ferrule", "row": "upper", "text": "-X1", "status": "ok", "box_px": [20, 20, 40, 30], "box_valid": True}],
        "lower": [], "unassigned": [], "rows": {"upper": "present", "lower": "empty"},
        "provider": {"model": "gemini-3.8-flash", "endpoint_path": "/api/v1/chat/completions", "prompt_version": "extract.v1"}
    }).model_dump(mode="json")

@pytest.mark.django_db
def test_project_creation_rejects_blank_and_casefold_duplicate():
    client = admin_client()
    blank = client.post(reverse("webapp:project_create"), {"name": "   "})
    assert blank.status_code == 400
    first = client.post(reverse("webapp:project_create"), {"name": "Line A"})
    duplicate = client.post(reverse("webapp:project_create"), {"name": "line a"})
    assert first.status_code == 200
    assert duplicate.status_code == 400
    assert Project.objects.count() == 1

@pytest.mark.django_db
def test_archiving_removes_project_from_active_list_and_preserves_references():
    project = Project.objects.create(name="Archive test")
    reference = GoldenReference.objects.create(project=project, device_class="Breaker", device_name="MCCB",
        admin_name="Admin", image_path="a/source.jpg", cropped_image_path="a/crop.png", metadata_path="a/metadata.json",
        metadata={"kept": True}, original_metadata={"ai": True})
    client = admin_client()
    result = client.post(reverse("webapp:project_archive", args=[project.id]))
    assert result.status_code == 200
    assert not Project.objects.filter(is_archived=False).exists()
    reference.refresh_from_db()
    assert reference.metadata == {"kept": True}
    assert reference.project.is_archived

def test_crop_uses_requested_original_pixel_coordinates():
    image = Image.new("RGB", (120, 80), (255, 0, 0))
    class Loaded:
        rgb = image
        size = image.size
    payload = crop_png(Loaded(), {"x": 12, "y": 8, "width": 48, "height": 40})
    with Image.open(io.BytesIO(payload)) as result:
        assert result.size == (48, 40)
        assert result.getpixel((0, 0)) == (255, 0, 0)

@pytest.mark.django_db
def test_project_create_endpoint_enforces_csrf():
    client = Client(enforce_csrf_checks=True)
    response = client.post(reverse("webapp:project_create"), {"name": "Blocked"})
    assert response.status_code == 403

@pytest.mark.django_db
def test_project_archive_is_idempotent_and_historical_project_is_retained():
    project = Project.objects.create(name="Archive once")
    client = admin_client()
    assert client.post(reverse("webapp:project_archive", args=[project.id])).status_code == 200
    assert Project.objects.filter(id=project.id).exists()
    assert Project.objects.get(id=project.id).archived_at is not None

@pytest.mark.django_db
def test_generation_uses_cropped_upload_once_and_scopes_draft_to_session(tmp_path):
    project = Project.objects.create(name="Mocked engine")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    session_key = client.session.session_key
    fixture = Path(__file__).parent / "fixtures" / "synthetic_device.png"
    data = {"project_id": str(project.id), "device_class": "Breaker", "admin_name": "Operator",
            "description": "", "crop": '{"x":10,"y":10,"width":400,"height":300}', "generation_key": str(uuid4()),
            "image": SimpleUploadedFile("device.png", fixture.read_bytes(), content_type="image/png")}
    with override_settings(MEDIA_ROOT=tmp_path), patch("webapp.views.inspect_bytes", return_value=(sample_perception(), b"overlay")) as engine:
        response = client.post(reverse("webapp:generate"), data)
        assert response.status_code == 200
        engine.assert_called_once()
        draft = GenerationDraft.objects.get(session_key=session_key)
        assert draft.state == "ready"
        assert draft.crop_box == {"x": 10, "y": 10, "width": 400, "height": 300}
        assert (tmp_path / draft.crop_image_path).is_file()
        other = admin_client()
        assert other.get(reverse("webapp:draft_image", args=[draft.id, "crop"])).status_code == 404

@pytest.mark.django_db
def test_corrections_reject_coordinates_and_keep_ai_result(tmp_path):
    project = Project.objects.create(name="Correction test")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    crop = tmp_path / "draft" / "crop.png"
    crop.parent.mkdir(parents=True)
    crop.write_bytes((Path(__file__).parent / "fixtures" / "synthetic_device.png").read_bytes())
    draft = GenerationDraft.objects.create(session_key=client.session.session_key, project=project, created_by=client._panelsight_user,
        device_class="Breaker", admin_name="Operator", crop_image_path="draft/crop.png", perception=sample_perception(),
        original_perception=sample_perception(), state="ready")
    url = reverse("webapp:correct", args=[draft.id])
    with override_settings(MEDIA_ROOT=tmp_path), patch("webapp.views.regenerate_overlay", return_value=b"annotation"):
        bad = client.post(url, data='{"revision":1,"edits":{"U01":{"box_px":[1,2,3,4]}}}', content_type="application/json")
        assert bad.status_code == 400
        draft.refresh_from_db()
        assert draft.revision == 1
        good = client.post(url, data='{"revision":1,"edits":{"U01":{"text":"-X2"}}}', content_type="application/json")
        assert good.status_code == 200
        draft.refresh_from_db()
        assert draft.perception["upper"][0]["text"] == "-X2"
        assert draft.original_perception["upper"][0]["text"] == "-X1"
        assert draft.corrections[0]["before"] == "-X1"
        stale = client.post(url, data='{"revision":1,"edits":{"U01":{"text":"-X3"}}}', content_type="application/json")
        assert stale.status_code == 409
