"""Phase 5 application tests (Django). Written for the repository test runner; they were NOT
executed in the delivery sandbox because the full Django project was unavailable there."""
from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings

from tests.phase5.helpers import run, tb, two, v5


class WiringPresentationTests(SimpleTestCase):
    def test_rows_template_and_operator_names(self):
        from webapp.services.phase5 import wiring_presentation
        ref = two()
        case = v5(ref, [ref[0], tb(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"], skip_up=(1,))], tag="app")
        report = run(case)
        pres = wiring_presentation(report)
        html = render_to_string("webapp/_wiring_rows.html", {"wiring": pres})
        self.assertIn("Recapture or reprocess", html)
        self.assertEqual(pres["diagnostics"], [])                     # technical diagnostics hidden from operators

    def test_v2_report_round_trip_through_reporting(self):
        from webapp.services.reporting import parse_report, report_columns
        report = run(v5(two(), two(), tag="apprt"))
        parsed = parse_report(report.to_dict())
        self.assertEqual(parsed.to_json(), report.to_json())
        self.assertTrue(report_columns(parsed)["reference_evidence"])

    @override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True)
    def test_signature_required_by_default(self):
        from webapp.services.phase5 import signature_required
        self.assertTrue(signature_required())


import hashlib
import json
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from tests.test_phase4_workflow import groups, inference, picture, post
from webapp.models import (AbsenceVerificationRecord, ComparisonResult, GenerationDraft, GoldenReference,
                           Inspection, Project, ProjectAccess)
from webapp.services.comparison import compare_inspection
from webapp.services.reporting import parse_report


@pytest.fixture
def pilot_env(tmp_path):
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references",
                           PANELSIGHT_REQUIRE_WIRING_SIGNATURE=True,
                           PANELSIGHT_ABSENCE_VERIFICATION_CONFIG=None,
                           PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG=None):
        project = Project.objects.create(name="Phase 5 pilot")
        admin = get_user_model().objects.create_user(username="pilot-admin")
        inspector = get_user_model().objects.create_user(username="pilot-inspector")
        ProjectAccess.objects.create(project=project, user=admin, role=ProjectAccess.Role.ADMINISTRATOR)
        ProjectAccess.objects.create(project=project, user=inspector, role=ProjectAccess.Role.ASSOCIATE)
        client = Client()
        client.force_login(admin)
        client.get(reverse("webapp:setup"))
        yield client, project, admin, inspector


def _generate_pilot(pilot_env, specs, name="Assembly", supersedes=None):
    client, project, _, _ = pilot_env
    fields = {"project_id": str(project.id), "device_name": name, "admin_name": "Pilot admin",
              "description": "", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")}
    if supersedes:
        fields["supersedes_reference_id"] = str(supersedes.id)
    with patch("webapp.views.inspect_bytes", side_effect=inference(specs, "reference-run")):
        response = client.post(reverse("webapp:generate"), fields)
    assert response.status_code == 200, response.content
    draft = GenerationDraft.objects.get(pk=response.json()["draft_id"])
    page = client.get(reverse("webapp:setup"))
    proposal = page.context["wiring_proposal"]
    assert proposal and proposal["token"], page.content[:500]
    payload = {"wiring_approval": {"token": proposal["token"], "image_reviewed": True, "ownership_decisions": []}}
    return draft, payload


def _approve_pilot(pilot_env, specs, name="Assembly", supersedes=None):
    draft, payload = _generate_pilot(pilot_env, specs, name, supersedes)
    response = post(pilot_env[0], "submit", [draft.id], payload)
    assert response.status_code == 200, response.content
    return GoldenReference.objects.get(pk=response.json()["reference_id"])


def _inspect_pilot(pilot_env, ref, specs):
    client, project, _, _ = pilot_env
    fields = {"project_id": str(project.id), "golden_reference_id": str(ref.id), "panel_id": "P5",
              "associate_name": "Inspector", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "generation_key": str(uuid4()), "image": SimpleUploadedFile("crop.png", picture(), content_type="image/png")}
    with patch("webapp.inspection_views.run_hierarchical_inspection", side_effect=inference(specs, "inspection-run")):
        response = client.post(reverse("webapp:inspection_generate"), fields)
    assert response.status_code == 200, response.content
    from webapp.models import InspectionDraft
    draft = InspectionDraft.objects.get(pk=response.json()["draft_id"])
    response = post(client, "inspection_submit", [draft.id], {"revision": draft.revision})
    assert response.status_code == 200, response.content
    return Inspection.objects.get(source_draft=draft)


@pytest.mark.django_db(transaction=True)
def test_pilot_reference_and_inspection_lifecycle(pilot_env):
    from adaptive_verification.absence import AbsenceConfig
    from webapp.services.phase5 import compare_and_verify_safely
    specs = groups()
    ref = _approve_pilot(pilot_env, specs)
    signature = ref.metadata["phase5"]["wiring_signature"]
    assert signature["reference"]["reference_id"] == str(ref.id)
    assert len(signature["devices"]) == 3
    assert all(p["verified_terminal"] is None for d in signature["devices"]
               for row in (d["upper"], d["lower"]) for p in row["positions"])
    inspection = _inspect_pilot(pilot_env, ref, specs)
    first = ComparisonResult.objects.get(inspection=inspection)
    report = parse_report(first.result)
    assert report.schema_version == "panelsight.hierarchical_comparison.v3"
    assert report.status.value == "PASS", report.status_reason
    assert inspection.metadata["golden_reference"]["wiring_signature_sha256"] == signature["signature_sha256"]
    assert all(r.status == "MATCH" for d in report.wiring for r in (d.upper, d.lower))
    page = pilot_env[0].get(reverse("webapp:inspection_review", args=[inspection.id]))
    assert page.status_code == 200 and b"expected sequence" in page.content
    assert compare_inspection(inspection.id).fingerprint == report.fingerprint
    compare_inspection(inspection.id, new_revision=True)
    first.refresh_from_db()
    assert first.result["fingerprint"] == report.fingerprint
    assert ComparisonResult.objects.filter(inspection=inspection).count() == 2
    assert not AbsenceVerificationRecord.objects.filter(inspection=inspection).exists()
    with patch("webapp.services.phase5.absence_config", return_value=AbsenceConfig(enabled=True)), \
            patch("webapp.services.phase5._execute") as targeted:
        assert compare_and_verify_safely(inspection.id) == "PASS"
        targeted.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_single_image_review_approves_displayed_wiring(pilot_env):
    client, _, admin, _ = pilot_env
    draft, payload = _generate_pilot(pilot_env, groups())
    page = client.get(reverse("webapp:setup"))
    assert b'data-wiring-token' in page.content
    assert b'data-wiring-required' in page.content
    assert page.content.count(b'data-reference-image-review') == 1
    assert page.content.count(b'type="checkbox"') == 1
    assert b'Wiring configuration</h3>' not in page.content
    unchecked = {"wiring_approval": {**payload["wiring_approval"], "image_reviewed": False}}
    assert post(client, "submit", [draft.id], unchecked).status_code == 422
    missing = {"wiring_approval": {"token": payload["wiring_approval"]["token"]}}
    assert post(client, "submit", [draft.id], missing).status_code == 422
    response = post(client, "submit", [draft.id], payload)
    assert response.status_code == 200, response.content
    reference = GoldenReference.objects.get(pk=response.json()["reference_id"])
    signature = reference.metadata["phase5"]["wiring_signature"]
    assert signature["approval"]["approved_by"] == admin.get_username()
    assert len(signature["devices"]) == 3


@pytest.mark.django_db(transaction=True)
def test_submit_does_not_attest_missing_objects(pilot_env):
    specs = groups()
    reference = _approve_pilot(pilot_env, specs)
    changed = list(specs)
    changed[0] = replace(changed[0], upper=changed[0].upper[:1])
    inspection = _inspect_pilot(pilot_env, reference, changed)
    report = parse_report(inspection.current_comparison.result)
    assert any(f.supporting_evidence.get("diagnostic_code") == "SUSPECTED_MISSING_FERRULE" for f in report.findings)
    from webapp.models import AbsenceAttestationRecord
    from webapp.services.absence_review import absence_candidates
    assert not AbsenceAttestationRecord.objects.filter(inspection=inspection).exists()
    candidate = next(c for c in absence_candidates(report) if c["kind"] == "ferrule_slot")
    data = {"revision": str(inspection.current_comparison_id), "kind": candidate["kind"], "target": candidate["target"],
            "region": ",".join(map(str, candidate["region"]))}
    response = pilot_env[0].post(reverse("webapp:attest_absence", args=[inspection.id]), data)
    assert response.status_code == 422
    assert not AbsenceAttestationRecord.objects.filter(inspection=inspection).exists()


@pytest.mark.django_db(transaction=True)
def test_approval_rejects_stale_tampered_and_unauthorized(pilot_env):
    client, project, admin, _ = pilot_env
    draft, payload = _generate_pilot(pilot_env, groups())
    assert post(client, "submit", [draft.id], {"confirmed": True, "reviewed_devices": ["D01", "D02", "D03"]}).status_code == 422
    bad = {**payload, "wiring_approval": {**payload["wiring_approval"], "token": "altered"}}
    assert post(client, "submit", [draft.id], bad).status_code == 422
    GenerationDraft.objects.filter(pk=draft.id).update(revision=draft.revision + 1)
    assert post(client, "submit", [draft.id], payload).status_code == 422
    GenerationDraft.objects.filter(pk=draft.id).update(revision=draft.revision)
    ProjectAccess.objects.filter(project=project, user=admin).delete()
    assert post(client, "submit", [draft.id], payload).status_code == 403
    assert not GoldenReference.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_corrected_reference_requires_fresh_approval_then_passes(pilot_env):
    client = pilot_env[0]
    specs = groups()
    draft, old_payload = _generate_pilot(pilot_env, specs)
    observation = draft.perception["devices"][0]["upper"][0]["obs_id"]
    corrected = "-X1-99"
    response = post(client, "correct", [draft.id], {
        "revision": draft.revision, "edits": {observation: {"text": corrected, "status": "ok"}}})
    assert response.status_code == 200, response.content
    assert post(client, "submit", [draft.id], old_payload).status_code == 422
    page = client.get(reverse("webapp:setup"))
    proposal = page.context["wiring_proposal"]
    assert proposal["token"] != old_payload["wiring_approval"]["token"]
    payload = {**old_payload, "wiring_approval": {**old_payload["wiring_approval"], "token": proposal["token"]}}
    response = post(client, "submit", [draft.id], payload)
    assert response.status_code == 200, response.content
    reference = GoldenReference.objects.get(pk=response.json()["reference_id"])
    signature = reference.metadata["phase5"]["wiring_signature"]
    assert signature["reference"]["corrections"] > 0
    assert signature["devices"][0]["upper"]["positions"][0]["ferrules"][0]["text"] == corrected
    observed = list(specs)
    device = observed[0]
    observed[0] = replace(device, upper=(replace(device.upper[0], text=corrected), *device.upper[1:]))
    inspection = _inspect_pilot(pilot_env, reference, observed)
    assert parse_report(inspection.current_comparison.result).status.value == "PASS"


@pytest.mark.django_db(transaction=True)
def test_missing_label_can_be_saved_without_confirming_absence(pilot_env):
    specs = groups()
    specs[0] = replace(specs[0], label=None, label_state="absent")
    draft, payload = _generate_pilot(pilot_env, specs)
    response = post(pilot_env[0], "submit", [draft.id], payload)
    assert response.status_code == 200, response.content
    signature = GoldenReference.objects.get(pk=response.json()["reference_id"]).metadata["phase5"]["wiring_signature"]
    assert signature["devices"][0]["label"]["state"] == "unresolved"
    assert signature["devices"][0]["label"]["text"] is None
    assert not signature["approval"]["completeness_confirmed"]
    reference = GoldenReference.objects.get(pk=response.json()["reference_id"])
    inspection = _inspect_pilot(pilot_env, reference, groups())
    report = parse_report(inspection.current_comparison.result)
    assert report.status.value == "INCOMPLETE", report.status_reason
    assert "INSPECTION_INCOMPLETE" in {f.code for f in report.findings}
    assert not any(f.code == "MISSING_DEVICE_LABEL" for f in report.findings)


@pytest.mark.parametrize("change,expected", [
    ("wrong", "WRONG_FERRULE_ID"), ("swap", "SWAPPED_FERRULES"),
    ("missing", "INSPECTION_INCOMPLETE"), ("device", "WRONG_DEVICE_ID"),
])
@pytest.mark.django_db(transaction=True)
def test_pilot_defects_are_persisted(pilot_env, change, expected):
    specs = groups()
    ref = _approve_pilot(pilot_env, specs)
    changed = list(specs)
    d = changed[0]
    if change == "wrong":
        changed[0] = replace(d, upper=(replace(d.upper[0], text="-WRONG"), *d.upper[1:]))
    elif change == "swap":
        changed[0] = replace(d, upper=tuple(replace(f, text=d.upper[1-i].text) for i, f in enumerate(d.upper)))
    elif change == "missing":
        changed[0] = replace(d, upper=d.upper[:1])
    else:
        changed[0] = replace(d, label="X77")
    inspection = _inspect_pilot(pilot_env, ref, changed)
    report = parse_report(inspection.current_comparison.result)
    assert expected in {f.code for f in report.findings}, report.status_reason
    assert report.status.value != "PASS"


@pytest.mark.django_db(transaction=True)
def test_absence_claim_prevents_duplicate_paid_requests(pilot_env):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from django.db import close_old_connections
    from adaptive_verification.absence import AbsenceConfig, execute_absence_plan
    from tests.phase5.helpers import FakeClient
    from webapp.services.phase5 import verify_absences

    specs = groups()
    ref = _approve_pilot(pilot_env, specs)
    changed = list(specs)
    changed[0] = replace(changed[0], upper=changed[0].upper[:1])
    inspection = _inspect_pilot(pilot_env, ref, changed)
    entered, release = Event(), Event()
    transport = FakeClient({"region_visible": "fully_visible", "occupancy": "empty", "obstruction": False})

    def blocked(plan, image, client, execute):
        entered.set()
        assert release.wait(10)
        return asyncio.run(execute(plan, image, transport))

    def worker():
        close_old_connections()
        try:
            return verify_absences(inspection.id)
        finally:
            close_old_connections()

    with patch("webapp.services.phase5.absence_config", return_value=AbsenceConfig(enabled=True)), \
            patch("webapp.services.phase5._execute", side_effect=blocked) as execute, ThreadPoolExecutor(2) as pool:
        first = pool.submit(worker)
        try:
            assert entered.wait(10)
            assert verify_absences(inspection.id) == "INCOMPLETE"
        finally:
            release.set()
        assert first.result(timeout=15) == "FAIL"
        assert execute.call_count == 1 and len(transport.requests) == 1
    claim = AbsenceVerificationRecord.objects.get(inspection=inspection)
    assert claim.state == AbsenceVerificationRecord.State.COMPLETED
    inspection.refresh_from_db()
    report = parse_report(inspection.current_comparison.result)
    assert "MISSING_FERRULE" in {f.code for f in report.findings}
    assert ComparisonResult.objects.filter(inspection=inspection).count() == 2


@pytest.mark.django_db(transaction=True)
def test_failed_absence_claim_is_not_retried_and_admin_can_attest(pilot_env):
    from adaptive_verification.absence import AbsenceConfig
    from webapp.services.absence_review import absence_candidates
    from webapp.services.phase5 import verify_absences

    specs = groups()
    ref = _approve_pilot(pilot_env, specs)
    changed = list(specs)
    changed[0] = replace(changed[0], upper=changed[0].upper[:1])
    inspection = _inspect_pilot(pilot_env, ref, changed)
    with patch("webapp.services.phase5.absence_config", return_value=AbsenceConfig(enabled=True)), \
            patch("webapp.services.phase5._execute", side_effect=TimeoutError) as execute:
        with pytest.raises(TimeoutError):
            verify_absences(inspection.id)
        assert verify_absences(inspection.id) == "INCOMPLETE"
        assert execute.call_count == 1
    assert AbsenceVerificationRecord.objects.get(inspection=inspection).state == AbsenceVerificationRecord.State.FAILED
    inspection.refresh_from_db()
    report = parse_report(inspection.current_comparison.result)
    candidate = next(c for c in absence_candidates(report) if c["kind"] == "ferrule_slot")
    data = {"revision": str(inspection.current_comparison_id), "kind": candidate["kind"], "target": candidate["target"],
            "region": ",".join(map(str, candidate["region"])), "visible_empty": "yes"}
    response = pilot_env[0].post(reverse("webapp:attest_absence", args=[inspection.id]), data)
    assert response.status_code == 302, response.content
    inspection.refresh_from_db()
    assert "MISSING_FERRULE" in {f.code for f in parse_report(inspection.current_comparison.result).findings}


@pytest.mark.django_db(transaction=True)
def test_panel_batch_uses_signed_reference(pilot_env):
    from webapp.services import panels
    client, project, _, _ = pilot_env
    specs = groups()
    ref = _approve_pilot(pilot_env, specs)
    prepared = client.post(reverse("webapp:panel_prepare"), {
        "project_id": str(project.id), "panel_id": "P-BATCH", "inspector_name": "Inspector",
        "reference_id": str(ref.id), "request_key": str(uuid4()),
        "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
        "image": SimpleUploadedFile("panel.png", picture(), content_type="image/png"),
    })
    assert prepared.status_code == 200, prepared.content
    draft_id = prepared.json()["draft_id"]
    with patch("webapp.panel_views.panels.dispatch"):
        started = post(client, "panel_start", [project.id], {"panel_id": "P-BATCH", "inspector_name": "Inspector",
                      "request_key": str(uuid4()), "draft_ids": [draft_id]})
    assert started.status_code == 200, started.content
    with patch("webapp.services.panels.run_hierarchical_inspection", side_effect=inference(specs, "panel-run")):
        panels.process_device(draft_id)
    with patch("webapp.panel_views.panels.resume_comparisons"):
        submitted = post(client, "panel_submit", [started.json()["batch_id"]], {})
    assert submitted.status_code == 200, submitted.content
    inspection = Inspection.objects.get(pk=submitted.json()["inspection_ids"][0])
    from webapp.services.phase5 import compare_and_verify_safely
    assert compare_and_verify_safely(inspection.id) == "PASS"
    inspection.refresh_from_db()
    assert parse_report(inspection.current_comparison.result).schema_version == "panelsight.hierarchical_comparison.v3"
