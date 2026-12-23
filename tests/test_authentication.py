"""Authentication and application-wide authorization using isolated test databases."""
from tests.auth_helpers import assign_role
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import secrets
import sqlite3

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, override_settings
from django.urls import reverse
import pytest

from webapp.management.commands.reset_users import private_backup
from webapp.models import (AbsenceAttestationRecord, GenerationDraft, GoldenReference, Inspection,
                           InspectionDraft, PanelInspectionBatch, Project, RetiredUserAttribution)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def fast_test_hashing():
    with override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]):
        yield


def account(role=None, *, active=True):
    password = secrets.token_urlsafe(32)
    user = get_user_model().objects.create_user(username="operator-" + uuid4().hex, password=password, is_active=active)
    if role:
        assign_role(user, role)
    return user, password


@pytest.mark.parametrize("role,landing", [("ADMIN", "setup"), ("INSPECTOR", "inspect")])
def test_login_navigation_and_logout(role, landing):
    user, password = account(role)
    client = Client()
    old_session = client.session.session_key
    page = client.get(reverse("login"))
    assert b"sidebar" not in page.content and b"role" not in page.content.lower()
    response = client.post(reverse("login") + "?next=https://example.org/",
                           {"username": user.username, "password": password})
    assert response.status_code == 302 and response.url == reverse("webapp:" + landing)
    assert client.session.session_key != old_session
    for name in ("inspect", "inspection_results"):
        page = client.get(reverse("webapp:" + name))
        assert page.status_code == 200 and user.username.encode() in page.content and role.encode() in page.content
        assert (b'aria-label="Inspection Setup"' in page.content) == (role == "ADMIN")
        assert (b'aria-label="Inspection History"' in page.content) == (role == "ADMIN")
    assert client.get(reverse("logout")).status_code == 405
    assert client.post(reverse("logout")).status_code == 302
    assert "_auth_user_id" not in client.session
    assert client.get(reverse("webapp:inspect")).status_code == 302


def test_role_and_password_rejection_and_throttling():
    user, password = account()
    client = Client()
    url = reverse("login")
    assert client.post(url, {"username": user.username, "password": password}).status_code == 200
    assign_role(user, "ADMIN")
    second, _ = Group.objects.get_or_create(name="INSPECTOR")
    user.groups.add(second)
    assert client.post(url, {"username": user.username, "password": password}).status_code == 200
    user.groups.remove(second)
    user.is_active = False
    user.save()
    assert client.post(url, {"username": user.username, "password": password}).status_code == 200
    for _ in range(7):
        result = client.post(url, {"username": user.username, "password": "wrong"})
    assert result.status_code == 429 and int(result["Retry-After"]) > 0
    assert "_auth_user_id" not in client.session


def test_invalid_credentials_have_the_same_message():
    user, _ = account("ADMIN")
    client = Client()
    for username in (user.username, "unknown-operator"):
        response = client.post(reverse("login"), {"username": username, "password": "incorrect"})
        assert response.status_code == 200 and b"Invalid username or password." in response.content
        assert "_auth_user_id" not in client.session


def test_pages_and_direct_mutations():
    admin, _ = account("ADMIN")
    inspector, _ = account("INSPECTOR")
    project = Project.objects.create(name="Project")
    client = Client()
    assert client.get(reverse("webapp:setup")).status_code == 302
    assert client.get(reverse("webapp:inspect"), HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code == 403
    client.force_login(admin)
    for route in ("setup", "inspect", "inspection_results", "history"):
        assert client.get(reverse("webapp:" + route)).status_code == 200
    client.force_login(inspector)
    for route in ("setup", "history"):
        assert client.get(reverse("webapp:" + route)).status_code == 403
    for route, args in (
        ("project_create", []), ("project_archive", [project.pk]), ("generate", []),
        ("correct", [uuid4()]), ("submit", [uuid4()]), ("history_references", [project.pk]),
    ):
        assert client.post(reverse("webapp:" + route, args=args), {"project_id": project.pk}).status_code == 403
    assert client.get(reverse("webapp:panel_references", args=[project.pk])).status_code == 200
    assert client.get(reverse("webapp:reference_image", args=[uuid4(), "crop"])).status_code == 404
    assert client.get(reverse("webapp:inspection_review", args=[uuid4()]) + "?history=1").status_code == 403
    assert client.get(reverse("webapp:inspection_review_image", args=[uuid4(), "inspection"]) + "?history=1").status_code == 403
    assert client.get("/admin/").status_code == 404
    assert not Project.objects.filter(is_archived=True).exists()


def test_csrf_is_required():
    client = Client(enforce_csrf_checks=True)
    assert client.post(reverse("login"), {"username": "x", "password": "x"}).status_code == 403
    user, _ = account("ADMIN")
    client.force_login(user)
    assert client.post(reverse("logout")).status_code == 403


def test_development_mode_cannot_disable_authentication():
    with override_settings(DEBUG=True, PANELSIGHT_REQUIRE_AUTH=False):
        client = Client()
        assert client.get(reverse("webapp:setup")).status_code == 302
        assert client.post(reverse("webapp:project_create"), {"name": "Blocked"}).status_code == 403
        user = get_user_model().objects.create_superuser("root-without-role", password=secrets.token_urlsafe(32))
        client.force_login(user)
        assert client.get(reverse("webapp:setup")).status_code == 403


@pytest.mark.parametrize("case", ["duplicate", "role", "empty", "short", "mismatch"])
def test_provision_rejects_invalid_input(case):
    if case == "duplicate":
        account_name = "existing"
        get_user_model().objects.create_user(username=account_name)
    else:
        account_name = "" if case == "empty" else "new-user"
    role = "WRONG" if case == "role" else "ADMIN"
    password = "short" if case == "short" else secrets.token_urlsafe(32)
    confirm = "different" if case == "mismatch" else password
    with patch("builtins.input", side_effect=[account_name, role]), \
         patch("getpass.getpass", side_effect=[password, confirm]), pytest.raises(CommandError):
        call_command("create_user", stdout=StringIO())
    assert get_user_model().objects.count() == (1 if case == "duplicate" else 0)


@pytest.mark.parametrize("role", ["ADMIN", "INSPECTOR"])
def test_provision_hashes_and_assigns_one_role(role):
    password = secrets.token_urlsafe(32)
    output = StringIO()
    with patch("builtins.input", side_effect=["new-user", role]), \
         patch("getpass.getpass", side_effect=[password, password]):
        call_command("create_user", stdout=output)
    user = get_user_model().objects.get(username="new-user")
    assert user.check_password(password) and user.password != password and password not in output.getvalue()
    assert not user.is_superuser and list(user.groups.values_list("name", flat=True)) == [role]


def test_reset_preserves_records_and_attribution(tmp_path):
    user, _ = account("ADMIN")
    client = Client()
    client.force_login(user)
    project = Project.objects.create(name="Preserved")
    reference = GoldenReference.objects.create(project=project, submitted_by=user, device_class="Device",
        image_path="source.png", cropped_image_path="crop.png", metadata_path="meta.json",
        metadata={}, original_metadata={})
    draft = InspectionDraft.objects.create(project=project, golden_reference=reference, created_by=user,
        session_key=client.session.session_key, panel_id="P", associate_name="Operator",
        reference_metadata_sha256="a", reference_image_sha256="b")
    inspection = Inspection.objects.create(source_draft=draft, golden_reference=reference, submitted_by=user,
        panel_id="P", associate_name="Operator", attempt_number=1, source_image_path="a",
        image_path="b", annotated_image_path="c", metadata_path="d", original_perception={},
        perception={}, metadata={}, processing_status="complete", reference_metadata_sha256="a",
        reference_image_sha256="b")
    AbsenceAttestationRecord.objects.create(inspection=inspection, verified_by=user, kind="test",
                                            target_id="t", payload={})
    call_command("reset_users", dry_run=True, stdout=StringIO())
    assert get_user_model().objects.count() == 1
    with patch("webapp.management.commands.reset_users.private_backup", return_value=tmp_path):
        call_command("reset_users", quiesced=True, confirm="RESET-USERS", backup_dir=str(tmp_path), stdout=StringIO())
    assert not get_user_model().objects.exists() and not Session.objects.exists()
    reference.refresh_from_db()
    inspection.refresh_from_db()
    assert reference.submitted_by_id is None and inspection.submitted_by_id is None
    assert Project.objects.filter(pk=project.pk).exists() and AbsenceAttestationRecord.objects.count() == 1
    assert RetiredUserAttribution.objects.filter(username=user.username).count() == 4


def test_reset_refuses_busy_work_before_backup(tmp_path):
    user, _ = account("ADMIN")
    project = Project.objects.create(name="Busy")
    PanelInspectionBatch.objects.create(project=project, created_by=user, request_key=uuid4(),
        session_key="session", panel_id="P", inspector_name="Operator", state="processing")
    with patch("webapp.management.commands.reset_users.private_backup") as backup:
        with pytest.raises(CommandError):
            call_command("reset_users", quiesced=True, confirm="RESET-USERS", backup_dir=str(tmp_path))
        backup.assert_not_called()
    assert get_user_model().objects.filter(pk=user.pk).exists()


def test_private_backup_is_valid(tmp_path):
    source = tmp_path / "source.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE sample (id INTEGER)")
        db.execute("INSERT INTO sample VALUES (1)")
    connection = SimpleNamespace(vendor="sqlite", settings_dict={"NAME": str(source)})
    destination = private_backup(tmp_path / "private", connection)
    with sqlite3.connect(destination / "database.sqlite3") as db:
        assert db.execute("SELECT * FROM sample").fetchall() == [(1,)]
