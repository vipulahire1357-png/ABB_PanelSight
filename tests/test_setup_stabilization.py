"""Regression checks for setup conflicts and persistent development sessions."""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.test import Client
from django.test import override_settings
from django.urls import reverse

from panelsight.dev_secret import development_secret
from tests.auth_helpers import assign_role
from tests.test_reference_transport import transport_env, create_group, prepare, generate
from webapp.models import ReferenceGroup
from webapp.services import reference_groups


@pytest.mark.django_db(transaction=True)
def test_conflict_open_resume_and_ownership(transport_env):
    from django.contrib.auth import get_user_model
    client, project, transport = transport_env
    group = create_group(client, project)
    user = get_user_model().objects.get(pk=client.session["_auth_user_id"])
    data = {"project_id": str(project.pk), "panel_id": "Panel 01", "vertical_id": "vertical 01",
            "admin_name": "Admin", "request_key": str(uuid4())}
    conflict = client.post(reverse("webapp:group_create"), data)
    assert conflict.status_code == 409 and conflict.json()["conflict_action"]["type"] == "open"
    second = Client()
    second.force_login(user)
    second.get(reverse("webapp:setup"))
    conflict = second.post(reverse("webapp:group_create"), data)
    assert conflict.json()["conflict_action"]["type"] == "resume"
    assert second.post(reverse("webapp:group_resume", args=[group])).status_code == 200
    stranger = assign_role(get_user_model().objects.create_user(username="other-admin"), "ADMIN")
    other = Client()
    other.force_login(stranger)
    conflict = other.post(reverse("webapp:group_create"), data)
    assert conflict.status_code == 409 and conflict.json()["conflict_action"] is None
    _, keys = prepare(second, group, transport, 1)
    generate(second, group)
    reference_groups.wait_for_workers()
    conflict = other.post(reverse("webapp:group_create"), data)
    assert conflict.status_code == 409 and conflict.json()["conflict_action"]["type"] == "open"
    assert other.get(reverse("webapp:group_detail", args=[group])).status_code == 200
    assert ReferenceGroup.objects.filter(project=project).count() == 1
    assert len(transport.calls) == len(keys)


def test_development_secret_is_stable_and_private(tmp_path):
    first = development_secret(tmp_path)
    assert len(first) >= 50 and development_secret(tmp_path) == first
    path = tmp_path / ".panelsight-dev-secret"
    assert first.encode() != path.read_bytes()
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0


def test_worker_and_web_use_project_env_outside_project_directory(tmp_path, monkeypatch):
    from webapp.services import perception
    (tmp_path / ".env").write_text("ABBY_API_KEY=test-project-key\nABBY_MAX_CONCURRENCY=5\n", encoding="utf-8")
    monkeypatch.delenv("ABBY_API_KEY", raising=False)
    monkeypatch.setenv("ABBY_MAX_CONCURRENCY", "2")
    monkeypatch.chdir(tmp_path.parent)
    with override_settings(BASE_DIR=tmp_path):
        web = perception.load_web_engine_settings()
        worker = reference_groups.load_settings()
    assert web.require_api_key() == worker.require_api_key() == "test-project-key"
    assert web.max_concurrency == worker.max_concurrency == 2


@pytest.mark.parametrize("generation", [True, False])
def test_legacy_review_with_populated_issues(generation):
    from tests.test_webapp import sample_perception
    from webapp.services.panel_output import review_data
    metadata = sample_perception()
    metadata["issues"] = [
        {"code": "UNREADABLE_LABEL", "message": "Label unreadable"},
        {"code": "DUPLICATE_DETECTION", "message": "Technical diagnostic"},
    ]
    draft = SimpleNamespace(perception=metadata, golden_reference=SimpleNamespace(registered_name="MCCB"))
    if generation:
        draft.device_class = "MCCB"
    result = review_data(draft)
    assert [i["code"] for i in result["warnings"]] == ["UNREADABLE_LABEL"]
    assert any(row["group"] == "Upper ferrule" for row in result["observations"])


def test_authenticated_session_survives_process_restart(tmp_path):
    root = Path(__file__).resolve().parents[1]
    (tmp_path / "restart_settings.py").write_text(
        "from panelsight.settings import *\n"
        "from panelsight.dev_secret import development_secret\n"
        "import os\nfrom pathlib import Path\n"
        "SECRET_KEY = development_secret(Path(os.environ['TEST_ROOT']))\n"
        "ALLOWED_HOSTS = ['testserver', 'localhost']\n"
        "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', "
        "'NAME': Path(os.environ['TEST_ROOT']) / 'restart.sqlite3'}}\n", encoding="utf-8")
    env = os.environ.copy()
    env.pop("PANELSIGHT_DJANGO_SECRET", None)
    env.update(DJANGO_SETTINGS_MODULE="restart_settings", TEST_ROOT=str(tmp_path),
               PYTHONPATH=os.pathsep.join((str(tmp_path), str(root))))
    first = """
import django
django.setup()
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.test import Client
from tests.auth_helpers import assign_role
call_command('migrate', verbosity=0)
user = assign_role(get_user_model().objects.create_user(username='restart-test'), 'ADMIN')
client = Client()
client.force_login(user)
print(client.session.session_key)
"""
    second = """
import django, os
django.setup()
from django.conf import settings
from django.test import Client
client = Client()
client.cookies[settings.SESSION_COOKIE_NAME] = os.environ['TEST_SESSION']
assert client.get('/').status_code == 200
assert client.post('/accounts/logout/').status_code == 302
assert client.get('/').status_code == 302
"""
    login = subprocess.run([sys.executable, "-c", first], env=env, cwd=root, capture_output=True, text=True)
    assert login.returncode == 0, "Session setup subprocess failed"
    env["TEST_SESSION"] = login.stdout.strip().splitlines()[-1]
    check = subprocess.run([sys.executable, "-c", second], env=env, cwd=root, capture_output=True, text=True)
    assert check.returncode == 0, "Session restart verification failed"
