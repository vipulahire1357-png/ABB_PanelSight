"""Exercise Inspection Setup over a real local HTTP server with mocked ABBY transport."""
import html
import json
import re
import secrets
from collections import Counter
from uuid import uuid4

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse

from inspection_engine import load_settings
from inspection_engine.abby_client import AbbyClient
from tests.auth_helpers import assign_role
from tests.test_reference_transport import CROP, Transport, sent_digest, synthetic_image
from webapp.models import GenerationDraft, GoldenReference, Project, ReferenceGroup
from webapp.services import admission, reference_groups
from webapp.services.inspections import validate_reference

pytestmark = pytest.mark.django_db(transaction=True)


def test_setup_over_http(live_server, tmp_path, monkeypatch):
    monkeypatch.setenv("ABBY_API_KEY", "offline-http-test-key")
    monkeypatch.setenv("ABBY_MAX_CONCURRENCY", "2")
    monkeypatch.setenv("ABBY_MAX_RETRIES", "0")
    monkeypatch.setattr(admission, "_gate", None)
    monkeypatch.setattr(admission, "_limit", None)
    monkeypatch.setattr(reference_groups, "_executor", None)
    transport = Transport()
    monkeypatch.setattr("inspection_engine.engine.AbbyClient",
                        lambda cfg: AbbyClient(cfg, transport=httpx.MockTransport(transport.handle)))
    password = secrets.token_urlsafe(24)
    user = assign_role(get_user_model().objects.create_user(username="http-admin", password=password), "ADMIN")
    try:
        with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references",
                               PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True):
            with httpx.Client(base_url=live_server.url, follow_redirects=False, timeout=30) as browser:
                assert browser.get("/").status_code == 302
                assert browser.get(reverse("login")).status_code == 200

                def post(url, **kwargs):
                    return browser.post(url, headers={"X-CSRFToken": browser.cookies.get("csrftoken", "")}, **kwargs)

                assert post(reverse("login"), data={"username": user.username, "password": password}).status_code == 302
                assert browser.get("/").status_code == 200
                assert browser.post(reverse("webapp:project_create"), data={"name": "Blocked"}).status_code == 403
                result = post(reverse("webapp:project_create"), data={"name": "HTTP setup"})
                assert result.status_code == 200
                project = Project.objects.get(pk=result.json()["id"])
                result = post(reverse("webapp:group_create"), data={"project_id": str(project.pk),
                    "panel_id": "Panel HTTP", "vertical_id": "Vertical HTTP", "admin_name": "Admin",
                    "request_key": str(uuid4())})
                assert result.status_code == 200
                group = result.json()["group_id"]
                ids, keys = [], []
                for i in range(4):
                    source = synthetic_image(i + 1)
                    key = sent_digest(source, load_settings())
                    keys.append(key)
                    transport.labels[key] = f"F{i + 201}"
                    result = post(reverse("webapp:group_prepare", args=[group]), data={
                        "device_name": f"Device {i + 1}", "request_key": str(uuid4()), "crop": json.dumps(CROP)},
                        files={"image": (f"source-{i}.png", source, "image/png")})
                    assert result.status_code == 200
                    ids.append(result.json()["draft_id"])
                assert not transport.calls
                assert post(reverse("webapp:group_generate", args=[group])).status_code == 200
                reference_groups.wait_for_workers()
                assert transport.calls == Counter(keys)
                assert browser.get(reverse("webapp:group_status", args=[group])).status_code == 200
                assert post(reverse("webapp:group_generate", args=[group])).status_code == 200
                for pk in ids:
                    detail = browser.get(reverse("webapp:group_device_detail", args=[pk]))
                    assert detail.status_code == 200
                    markup = detail.json()["html"]
                    token = html.unescape(re.search(r'data-wiring-token value="([^"]+)"', markup).group(1))
                    draft = GenerationDraft.objects.get(pk=pk)
                    assert browser.get(reverse("webapp:group_image", args=[pk, "annotated"])).status_code == 200
                    result = post(reverse("webapp:group_publish", args=[pk]), json={"revision": draft.revision,
                        "wiring_approval": {"token": token, "image_reviewed": True}})
                    assert result.status_code == 200
                assert ReferenceGroup.objects.get(pk=group).state == "completed"
                refs = GoldenReference.objects.filter(reference_group_id=group)
                assert refs.count() == 4 and transport.calls == Counter(keys)
                for ref in refs:
                    validate_reference(ref, project)
                    assert browser.get(reverse("webapp:group_device_detail", args=[ref.source_draft.pk])).status_code == 200
                assert post(reverse("logout")).status_code == 302
                assert browser.get("/").status_code == 302
    finally:
        reference_groups.wait_for_workers()
        if reference_groups._executor:
            reference_groups._executor.shutdown(wait=True)
