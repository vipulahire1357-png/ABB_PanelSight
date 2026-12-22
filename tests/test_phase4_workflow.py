"""Offline application tests for the Phase 4 evidence lifecycle."""
from dataclasses import replace
import hashlib
import io
import json
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image
import pytest

from hierarchical_comparison.synthetic import DeviceSpec, admin_definitions, build_perception, ferrules, terminal_group
from webapp.models import (AbsenceAttestationRecord, ComparisonResult, GenerationDraft, GoldenReference,
                           Inspection, InspectionDraft, Project, ProjectAccess)
from tests.phase5.helpers import missing_ferrule_candidate
from webapp.services.comparison import compare_inspection
from webapp.services.reporting import parse_report

pytestmark = pytest.mark.django_db(transaction=True)


def picture():
    stream = io.BytesIO()
    Image.new("RGB", (900, 600), "#aaaaaa").save(stream, "PNG")
    return stream.getvalue()


def groups():
    return [terminal_group(x, x + 200, label, [f"-{label}-1", f"-{label}-2"],
                           [f"-{label}-3", f"-{label}-4"], y0=180, y1=380)
            for x, label in ((40, "X1"), (330, "X2"), (620, "X9"))]


def fuses():
    result = []
    for i in range(5):
        x = 50 + i * 155
        label = f"F{201 + i}"
        result.append(DeviceSpec("fuse", (x, 180, x + 80, 380), label,
            upper=ferrules(x, x + 80, 1, 110, 160, [f"-{label}-1"], margin=12),
            lower=ferrules(x, x + 80, 1, 400, 450, [f"-{label}-2"], margin=12),
            upper_positions=1, lower_positions=1))
    return result


def mcb():
    return [DeviceSpec("mcb", (250, 180, 550, 380), "FCM10",
        upper=ferrules(250, 550, 3, 110, 160, ["-FCM10-1", "-FCM10-3", "-FCM10-5"]),
        lower=ferrules(250, 550, 3, 400, 450, ["-FCM10-2", "-FCM10-4", "-FCM10-6"]),
        upper_positions=3, lower_positions=3)]


@pytest.fixture
def env(tmp_path):
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references",
                           PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None, PANELSIGHT_REQUIRE_WIRING_SIGNATURE=False):
        project = Project.objects.create(name="Phase 4")
        user = get_user_model().objects.create_user(username="project-admin")
        associate = get_user_model().objects.create_user(username="associate")
        ProjectAccess.objects.create(project=project, user=user, role=ProjectAccess.Role.ADMINISTRATOR)
        ProjectAccess.objects.create(project=project, user=associate, role=ProjectAccess.Role.ASSOCIATE)
        client = Client()
        client.force_login(user)
        client.get(reverse("webapp:setup"))
        yield client, project, user, associate


def post(client, route, args, data):
    return client.post(reverse("webapp:" + route, args=args), json.dumps(data), content_type="application/json")


def inference(specs, role):
    def run(image, filename):
        p = build_perception(specs, width=900, height=600, inspection_id=role,
                             image_sha=hashlib.sha256(image).hexdigest(), name=filename)
        return p, None
    return run


def create_reference(env, specs, *, verified=True, supersedes=None):
    client, project, _, _ = env
    fields = {"project_id": str(project.id), "device_name": "Assembly", "admin_name": "Admin",
              "description": "", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")}
    if supersedes:
        fields["supersedes_reference_id"] = str(supersedes.id)
    with patch("webapp.views.inspect_bytes", side_effect=inference(specs, "reference-run")):
        response = client.post(reverse("webapp:generate"), fields)
    assert response.status_code == 200, response.content
    draft = GenerationDraft.objects.get(pk=response.json()["draft_id"])
    assert draft.state == "ready", draft.perception
    payload = {"confirmed": True, "reviewed_devices": [d["obs_id"] for d in draft.perception["devices"]]}
    if verified:
        payload["terminal_reviews"] = [
            {"reference_device_obs_id": d["reference_device_obs_id"], "row": d["row"],
             "terminals": d["terminals"], "confirmed": True} for d in admin_definitions(specs)]
    response = post(client, "submit", [draft.id], payload)
    assert response.status_code == 200, response.content
    return GoldenReference.objects.get(pk=response.json()["reference_id"])


def inspect(env, reference, specs):
    client, project, _, _ = env
    fields = {"project_id": str(project.id), "golden_reference_id": str(reference.id), "panel_id": "P1",
              "associate_name": "Inspector", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")}
    with patch("webapp.inspection_views.run_hierarchical_inspection", side_effect=inference(specs, "inspection-run")):
        response = client.post(reverse("webapp:inspection_generate"), fields)
    assert response.status_code == 200, response.content
    draft = InspectionDraft.objects.get(pk=response.json()["draft_id"])
    response = post(client, "inspection_submit", [draft.id], {"revision": draft.revision, "confirmed": True})
    assert response.status_code == 200, response.content
    return Inspection.objects.get(source_draft=draft)


@pytest.mark.parametrize("factory,count", [(groups, 3), (fuses, 5), (mcb, 1)])
def test_approved_reference_and_inspection_pass(env, factory, count):
    specs = factory()
    ref = create_reference(env, specs)
    inspection = inspect(env, ref, specs)
    record = ComparisonResult.objects.get(inspection=inspection)
    report = parse_report(record.result)
    assert report.schema_version == "panelsight.hierarchical_comparison.v4"
    assert report.status.value == "PASS", report.status_reason
    assert report.summary.inspection_devices == count
    assert len(report.devices) == count
    from webapp.services.history import file_spec, open_verified
    stream, content_type = open_verified(file_spec(ref, record, "comparison", "annotation"))
    with stream:
        assert stream.read(8) == b"\x89PNG\r\n\x1a\n"
    assert content_type == "image/png" and record.annotation_sha256
    assert ref.metadata["phase4"]["slot_model"]["reference"]["reference_id"] == str(ref.id)
    assert inspection.metadata["golden_reference"]["slot_model_sha256"] == report.evidence.slot_model_sha256
    assert compare_inspection(inspection.id).fingerprint == report.fingerprint
    assert ComparisonResult.objects.filter(inspection=inspection).count() == 1
    page = env[0].get(reverse("webapp:inspection_review", args=[inspection.id]))
    assert page.status_code == 200 and b"Upper terminals" in page.content
    image = env[0].get(reverse("webapp:inspection_review_image", args=[inspection.id, "inspection"]),
                       {"revision": str(record.id), "annotation": "1"})
    assert image.status_code == 200 and image["Content-Type"] == "image/png"
    assert env[0].get(reverse("webapp:history")).status_code == 200


def test_old_policy_is_recompared_without_rewriting_history(env):
    from django.test import RequestFactory
    from webapp.models import PanelInspectionBatch
    from webapp.services.comparison import panel_overview, validate_reference_integrity
    from webapp.services.comparison_policy import RECOMPARISON
    from webapp.services.panel_output import build_queue
    from webapp.services.review import result_listing

    specs = groups()
    ref = create_reference(env, specs)
    inspection = inspect(env, ref, [replace(specs[0], label="X77"), *specs[1:]])
    record = ComparisonResult.objects.get(inspection=inspection)
    assert record.status == "FAIL"
    original_id, old_id = record.id, uuid4()
    old = parse_report(record.result).model_copy(update={
        "comparison_id": str(old_id),
        "algorithm_version": "panelsight.hierarchical_comparison.algorithm.1.0.0",
        "fingerprint": hashlib.sha256(b"old policy").hexdigest(),
    })
    payload = (old.to_json() + "\n").encode()
    old_path = validate_reference_integrity(ref).class_folder / record.result_path
    old_path.write_bytes(payload)
    record.algorithm_version = old.algorithm_version
    record.fingerprint = old.fingerprint
    record.result = old.to_dict()
    record.result_sha256 = hashlib.sha256(payload).hexdigest()
    Inspection.objects.filter(pk=inspection.pk).update(current_comparison=None)
    ComparisonResult.objects.filter(pk=original_id).delete()
    record.pk = old_id
    record.save(force_insert=True)
    Inspection.objects.filter(pk=inspection.pk).update(current_comparison=record)

    client, project, user, _ = env
    batch = PanelInspectionBatch.objects.create(request_key=uuid4(), session_key=client.session.session_key,
        created_by=user, project=project, panel_id="P1", inspector_name="Inspector", state="submitted")
    Inspection.objects.filter(pk=inspection.pk).update(panel_batch=batch)
    InspectionDraft.objects.filter(pk=inspection.source_draft_id).update(batch=batch, state="submitted")
    query, summary, _ = result_listing(project, attempts="all", status=RECOMPARISON)
    assert list(query.values_list("id", flat=True)) == [inspection.id]
    assert summary == {"total": 1, "defects": 0, "incomplete": 0, "matches": 0}
    assert panel_overview(project, "P1")["panel_status"] == RECOMPARISON
    request = RequestFactory().get("/")
    request.session, request.user = client.session, user
    queue = build_queue(request, Project.objects.filter(pk=project.pk))
    assert queue["panel_rows"][0]["label"] == "Recomparison required"
    assert queue["panel_rows"][0]["devices"][0]["comparison"] == RECOMPARISON
    assert queue["panel_rows"][0]["counts"]["incomplete"] == 0
    detail = reverse("webapp:inspection_review", args=[inspection.id])
    assert b"Recompare with current policy" in client.get(detail).content
    image = reverse("webapp:inspection_review_image", args=[inspection.id, "inspection"])
    assert client.get(image, {"annotation": "1", "revision": str(record.id)}).status_code == 409
    assert client.get(image, {"annotation": "1", "revision": str(record.id), "history": "1"}).status_code == 200
    assert b"DEFECT" in client.get(detail, {"history": "1", "revision": str(record.id)}).content
    response = client.post(reverse("webapp:inspection_retry", args=[inspection.id]))
    assert response.status_code == 302
    inspection.refresh_from_db()
    assert inspection.current_comparison_id != record.id
    record.refresh_from_db()
    assert record.result == old.to_dict() and old_path.read_bytes() == payload


def test_defects_review_and_immutable_attestation_history(env):
    specs = groups()
    ref = create_reference(env, specs)
    changed = list(specs)
    a = changed[0]
    changed[0] = replace(a, upper=tuple(replace(f, text=a.upper[1 - i].text) for i, f in enumerate(a.upper)))
    changed[1] = replace(changed[1], upper=changed[1].upper[:1])
    changed[2] = replace(changed[2], label="X77")
    inspection = inspect(env, ref, changed)
    old = ComparisonResult.objects.get(inspection=inspection)
    report = parse_report(old.result)
    codes = {f.code for f in report.findings}
    assert {"SWAPPED_FERRULES", "WRONG_DEVICE_LABEL", "INSPECTION_INCOMPLETE"} <= codes
    assert report.status.value == "FAIL"
    candidate = missing_ferrule_candidate(report)
    client, _, _, associate = env
    url = reverse("webapp:attest_absence", args=[inspection.id])
    data = {"revision": str(old.id), "kind": candidate["kind"], "target": candidate["target"],
            "region": ",".join(map(str, candidate["region"])), "visible_empty": "yes"}
    client.force_login(associate)
    assert client.post(url, data).status_code == 410

    client.force_login(env[2])
    assert client.post(url, data).status_code == 410
    assert not AbsenceAttestationRecord.objects.filter(inspection=inspection).exists()
    inspection.refresh_from_db()
    assert inspection.current_comparison_id == old.id
    old.refresh_from_db()
    assert any(f.supporting_evidence.get("diagnostic_code") == "SUSPECTED_MISSING_FERRULE"
               for f in parse_report(old.result).findings)
    compare_inspection(inspection.id, new_revision=True)
    inspection.refresh_from_db()
    latest = parse_report(inspection.current_comparison.result)
    assert "MISSING_FERRULE" not in {f.code for f in latest.findings}
    assert compare_inspection(inspection.id).fingerprint == latest.fingerprint
    inspection.refresh_from_db()
    assert inspection.current_comparison_id != old.id
    assert ComparisonResult.objects.filter(inspection=inspection).count() == 2
    assert client.post(url, data).status_code == 410


def test_provisional_and_missing_reference_label_gate(env):
    specs = mcb()
    ref = create_reference(env, specs, verified=False)
    inspection = inspect(env, ref, specs)
    report = parse_report(ComparisonResult.objects.get(inspection=inspection).result)
    assert report.status.value == "PASS"
    assert not report.findings
    bad = [replace(specs[0], label=None, label_state="absent")]
    with patch("webapp.views.inspect_bytes", side_effect=inference(bad, "missing-label")):
        client, project, _, _ = env
        response = client.post(reverse("webapp:generate"), {"project_id": str(project.id), "device_name": "Other",
            "admin_name": "Admin", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")})
    draft = GenerationDraft.objects.get(pk=response.json()["draft_id"])
    response = post(client, "submit", [draft.id], {"confirmed": True, "reviewed_devices": ["D01"]})
    assert response.status_code == 422
    assert not GoldenReference.objects.filter(device_class="Other").exists()


def test_reference_versions_and_corruption(env, tmp_path):
    specs = mcb()
    first = create_reference(env, specs)
    before = json.dumps(first.metadata, sort_keys=True)
    second = create_reference(env, specs, supersedes=first)
    assert second.version == 2 and second.supersedes_id == first.id
    assert second.metadata["version"] == 2
    assert second.metadata["phase4"]["slot_model"]["reference"]["reference_version"] == "2"
    first.refresh_from_db()
    assert json.dumps(first.metadata, sort_keys=True) == before
    inspection = inspect(env, second, specs)
    record = ComparisonResult.objects.get(inspection=inspection)
    from django.conf import settings
    from pathlib import Path
    from webapp.services.storage import reference_path
    folder = reference_path(first.project.name, str(first.project.folder_id), second.device_class, str(second.id))
    (folder / inspection.metadata_path).write_text("{}")
    result = compare_inspection(inspection.id)
    assert result.status.value == "ERROR"
    record.refresh_from_db()
    assert record.status == "PASS"
    assert ComparisonResult.objects.filter(inspection=inspection).count() == 2


def test_optional_verification_is_bound_and_retained(env):
    from types import SimpleNamespace
    from spatial_engine import analyze_spatial
    from tests.hierarchical_comparison.helpers import verification
    from django.test import override_settings
    specs = mcb()
    def adaptive(image, filename, *args):
        p, _ = inference(specs, filename)(image, filename)
        spatial = analyze_spatial(p, image=image)
        case = SimpleNamespace(inspection_spatial=spatial, inspection_meta={"original_perception": p})
        evidence = verification(case, "D01-U01", text=specs[0].upper[0].text)
        return p, None, evidence.model_dump(mode="json")
    with override_settings(PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG="configured"), \
            patch("webapp.views.inspect_adaptive_bytes", side_effect=adaptive) as ref_ai, \
            patch("webapp.inspection_views.inspect_bound_hierarchical_bytes", side_effect=adaptive) as insp_ai:
        reference = create_reference(env, specs)
        inspection = inspect(env, reference, specs)
        assert reference.metadata["phase4"]["verification"]["evidence_sha256"]
        assert inspection.metadata["phase4"]["verification"]["evidence_sha256"]
        report = compare_inspection(inspection.id)
        assert report.evidence.reference_verification_sha256
        assert report.evidence.inspection_verification_sha256
        assert ref_ai.call_count == insp_ai.call_count == 1


def test_terminal_confirmation_requires_project_admin(env):
    client, project, _, associate = env
    client.force_login(associate)
    with patch("webapp.views.inspect_bytes", side_effect=inference(mcb(), "reference-run")):
        response = client.post(reverse("webapp:generate"), {"project_id": str(project.id), "device_name": "Other",
            "admin_name": "Admin", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")})
    draft = GenerationDraft.objects.get(pk=response.json()["draft_id"])
    payload = {"confirmed": True, "reviewed_devices": ["D01"], "terminal_reviews": [
        {"reference_device_obs_id": "D01", "row": "upper", "confirmed": True,
         "terminals": [{"start": 0.1, "end": 0.3, "capacity": 1, "expected_ferrule_count": 1}]}]}
    assert post(client, "submit", [draft.id], payload).status_code == 403
    assert not GoldenReference.objects.exists()


def test_device_detail_and_partial_batch_cannot_publish_panel_match(env):
    from webapp.models import PanelInspectionBatch
    from webapp.services.panel_results import panel_results
    specs = groups()
    ref = create_reference(env, specs)
    inspection = inspect(env, ref, specs)
    client, project, user, _ = env
    rows, summary = panel_results(project, inspection.panel_id)
    assert summary["status"] == "PASS" and len(rows) == len(specs)
    key = rows[0]["key"]
    url = reverse("webapp:inspection_review", args=[inspection.id])
    detail = client.get(url, {"device": key})
    assert detail.status_code == 200
    assert detail.context["selected_device"].reference_device_key == key
    assert len(detail.context["display_devices"]) == 1
    assert client.get(url, {"device": "invalid"}).status_code == 404
    batch = PanelInspectionBatch.objects.create(request_key=uuid4(), session_key=client.session.session_key,
        created_by=user, project=project, panel_id=inspection.panel_id, inspector_name="Inspector", state="submitted")
    Inspection.objects.filter(pk=inspection.id).update(panel_batch=batch)
    from webapp.models import InspectionDraft
    InspectionDraft.objects.filter(pk=inspection.source_draft_id).update(batch=batch)
    InspectionDraft.objects.create(session_key=client.session.session_key, project=project, golden_reference=ref,
        panel_id=inspection.panel_id, associate_name="Inspector", batch=batch, state="error",
        reference_metadata_sha256="0" * 64, reference_image_sha256="0" * 64)
    _, summary = panel_results(project, inspection.panel_id)
    assert summary["status"] != "PASS"
