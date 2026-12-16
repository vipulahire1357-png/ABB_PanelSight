"""Project access, evidence publication and production configuration regressions."""
import hashlib
import io
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image
import pytest

from inspection_engine.exceptions import ResponseParseError
from inspection_engine.validation import clean_status, parse_model_json
from webapp.models import GenerationDraft, GoldenReference, Project, ProjectAccess
from tests.test_inspections import perception_for


@pytest.mark.django_db
@override_settings(PANELSIGHT_REQUIRE_AUTH=True)
def test_project_roles_are_enforced_on_pages_and_direct_routes():
    user = get_user_model().objects.create_user(username="associate")
    project = Project.objects.create(name="Permitted")
    other = Project.objects.create(name="Private")
    ProjectAccess.objects.create(user=user, project=project, role=ProjectAccess.Role.ASSOCIATE)
    client = Client()
    assert client.get(reverse("webapp:history")).status_code == 302
    client.force_login(user)
    page = client.get(reverse("webapp:inspect"))
    assert b"Permitted" in page.content and b"Private" not in page.content
    assert client.get(reverse("webapp:project_references", args=[project.id])).status_code == 200
    assert client.get(reverse("webapp:project_references", args=[other.id])).status_code == 404
    assert client.post(reverse("webapp:project_archive", args=[project.id])).status_code == 404
    assert client.get(reverse("webapp:history_references", args=[project.id])).status_code == 404
    assert client.post(reverse("webapp:project_create"), {"name": "Unauthorized"}).status_code == 403
    assert client.get(reverse("webapp:inspection_results"), {"project": str(other.id)}).status_code == 400
    ProjectAccess.objects.filter(user=user).delete()
    assert client.get(reverse("webapp:project_references", args=[project.id])).status_code == 404


@pytest.mark.django_db
@override_settings(PANELSIGHT_REQUIRE_AUTH=True)
def test_project_creator_gets_membership_and_draft_requires_owner():
    user = get_user_model().objects.create_user(username="creator")
    user.user_permissions.add(Permission.objects.get(content_type__app_label="webapp", codename="add_project"))
    client = Client()
    client.force_login(user)
    client.get(reverse("webapp:setup"))
    response = client.post(reverse("webapp:project_create"), {"name": "Created"})
    project = Project.objects.get(pk=response.json()["id"])
    assert ProjectAccess.objects.filter(user=user, project=project, role="administrator").exists()
    draft = GenerationDraft.objects.create(project=project, session_key=client.session.session_key,
                                           device_class="Class", admin_name="Attribution", created_by=None)
    assert client.get(reverse("webapp:draft_image", args=[draft.id, "crop"])).status_code == 404


def test_provider_json_and_missing_status_are_conservative():
    for value in ('{"upper":[],"upper":[]}', '{"value":NaN}', 'prefix {"a":1,"a":2} suffix'):
        with pytest.raises(ResponseParseError):
            parse_model_json(value)
    assert clean_status(None)[0] == "ambiguous"


def test_uniform_image_is_rejected_before_api_call(settings):
    from inspection_engine import InspectionEngine
    from inspection_engine.schemas import ProcessingStatus
    from tests.conftest import FakeClient, synthetic_response
    client = FakeClient(primary=synthetic_response())
    result = InspectionEngine(settings, client=client).inspect_sync(Image.new("RGB", (400, 300), "white"))
    assert result.status == ProcessingStatus.ERROR
    assert result.perception.error.code == "image_invalid"
    assert result.perception.metrics.api_requests == 0 and not client.calls


@pytest.mark.django_db
def test_reference_submission_and_hash_mismatch(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(buf, format="PNG")
    data = buf.getvalue()
    project = Project.objects.create(name="Submission")
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "evidence"):
        client = Client()
        client.get(reverse("webapp:setup"))
        folder = tmp_path / "drafts" / "fixture"
        folder.mkdir(parents=True)
        (folder / "source.png").write_bytes(data)
        (folder / "crop.png").write_bytes(data)
        perception = perception_for(data)
        perception["devices_reported"] = 1
        draft = GenerationDraft.objects.create(session_key=client.session.session_key, project=project,
            device_class="Breaker", admin_name="Synthetic", source_image_path="fixture/source.png",
            crop_image_path="fixture/crop.png", perception=perception, original_perception=perception, state="ready")
        url = reverse("webapp:submit", args=[draft.id])
        payload = json.dumps({"confirmed": True, "review_rows": {"lower": True}})
        (folder / "crop.png").write_bytes(b"changed")
        assert client.post(url, payload, content_type="application/json").status_code == 409
        draft.refresh_from_db()
        assert draft.state == "ready" and not GoldenReference.objects.exists()
        (folder / "crop.png").write_bytes(data)
        response = client.post(url, payload, content_type="application/json")
        assert response.status_code == 200, response.content
        ref = GoldenReference.objects.get(pk=response.json()["reference_id"])
        assert ref.metadata["image_hashes"]["canonical_sha256"] == hashlib.sha256(data).hexdigest()
        assert client.post(url, payload, content_type="application/json").status_code == 409


@pytest.mark.django_db
def test_reference_status_correction_is_persisted_and_audited(tmp_path):
    project = Project.objects.create(name="Correction")
    client = Client()
    client.get(reverse("webapp:setup"))
    perception = perception_for(b"synthetic")
    perception["upper"][0]["status"] = "ambiguous"
    draft = GenerationDraft.objects.create(session_key=client.session.session_key, project=project,
        device_class="Breaker", admin_name="Synthetic", crop_image_path="fixture/crop.png",
        perception=perception, original_perception=perception, state="ready")
    from unittest.mock import patch
    with override_settings(MEDIA_ROOT=tmp_path), patch("webapp.views.regenerate_overlay", return_value=b"overlay"):
        response = client.post(reverse("webapp:correct", args=[draft.id]),
            json.dumps({"revision": 1, "edits": {"U01": {"status": "ok"}}}), content_type="application/json")
    assert response.status_code == 200
    draft.refresh_from_db()
    assert draft.perception["upper"][0]["status"] == "ok"
    assert draft.corrections[0]["field"] == "status" and draft.corrections[0]["before"] == "ambiguous"


def test_production_settings_fail_closed(tmp_path):
    env = os.environ.copy()
    env.update({"DJANGO_SETTINGS_MODULE": "panelsight.production", "PANELSIGHT_DJANGO_SECRET": secrets.token_hex(32),
        "PANELSIGHT_ALLOWED_HOSTS": "localhost", "PANELSIGHT_DATABASE_PATH": str(tmp_path / "db.sqlite3"),
        "PANELSIGHT_REFERENCE_ROOT": str(tmp_path / "evidence"), "PANELSIGHT_MEDIA_ROOT": str(tmp_path / "drafts"),
        "ABBY_VERIFY_SSL": "true", "ABBY_MODEL": "gemini-3.8-flash"})
    cmd = [sys.executable, "-c", "from django.conf import settings; assert not settings.DEBUG and settings.PANELSIGHT_REQUIRE_AUTH"]
    assert subprocess.run(cmd, env=env, capture_output=True).returncode == 0
    for key, value in (("PANELSIGHT_DJANGO_SECRET", "changeme"), ("PANELSIGHT_ALLOWED_HOSTS", "*"),
                       ("PANELSIGHT_ALLOWED_HOSTS", ".example.com"), ("ABBY_VERIFY_SSL", "false"),
                       ("PANELSIGHT_CSRF_TRUSTED_ORIGINS", "https://example.com/path"),
                       ("PANELSIGHT_HSTS_SECONDS", "-1")):
        assert subprocess.run(cmd, env={**env, key: value}, capture_output=True).returncode != 0
