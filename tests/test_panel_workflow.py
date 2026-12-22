"""Offline acceptance tests for panel preparation, perception and comparison."""
import copy
import hashlib
import io
import json
import threading
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
import pytest

from comparison_engine import synthetic as syn
from webapp.models import (ComparisonResult, GoldenReference, Inspection, InspectionDraft,
                           PanelInspectionBatch, Project, ProjectAccess)
from webapp.services import panels
from webapp.services.storage import draft_file, reference_file

pytestmark = pytest.mark.django_db(transaction=True)
NAMES = ["VMR", "Fuse", "MCB", "Terminal Block"]


def post_json(client, name, args, data):
    response = client.post(reverse("webapp:" + name, args=args), json.dumps(data), content_type="application/json")
    if name == "panel_submit" and response.status_code == 200:
        panels.wait_for_workers()
    return response


@pytest.fixture
def workspace(tmp_path):
    case = syn.make_case()
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"):
        project = Project.objects.create(name="INLVS")
        client = Client()
        client.get(reverse("webapp:setup"))

        def perception(image, *args):
            result = copy.deepcopy(case.insp_meta["perception"])
            result["inspection_id"] = uuid4().hex
            result["image"]["sha256"] = hashlib.sha256(image).hexdigest()
            result["device"]["name"] = "Untrusted provider name"
            return result, b"annotation"

        refs = []
        for name in NAMES:
            data = {"project_id": str(project.id), "device_name": name, "admin_name": "Admin",
                    "description": "", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
                    "generation_key": str(uuid4()), "image": SimpleUploadedFile("device.png", case.reference_image)}
            with patch("webapp.views.inspect_bytes", side_effect=perception):
                response = client.post(reverse("webapp:generate"), data)
            assert response.status_code == 200, response.content
            draft_id = response.json()["draft_id"]
            response = post_json(client, "submit", [draft_id], {"confirmed": True, "review_rows": {}})
            assert response.status_code == 200, response.content
            ref = GoldenReference.objects.get(pk=response.json()["reference_id"])
            assert ref.device_name == name
            assert ref.metadata["perception"]["device"]["name"] == name
            refs.append(ref)
        client.get(reverse("webapp:inspect"), {"project": str(project.id)})
        yield client, project, refs, case, perception, tmp_path


def prepare(client, project, ref, case, *, panel="PNL-001", inspector="Inspector", key=None, replace=None):
    data = {"project_id": str(project.id), "panel_id": panel, "inspector_name": inspector,
            "reference_id": str(ref.id), "request_key": str(key or uuid4()),
            "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "image": SimpleUploadedFile("panel.png", case.inspection_image)}
    if replace:
        data["replace_id"] = str(replace)
    return client.post(reverse("webapp:panel_prepare"), data)


def start(client, project, ids, *, panel="PNL-001", inspector="Inspector", key=None):
    return post_json(client, "panel_start", [project.id], {
        "panel_id": panel, "inspector_name": inspector, "request_key": str(key or uuid4()),
        "draft_ids": list(map(str, ids))})


def test_four_devices_direct_and_optional_correction(workspace):
    client, project, refs, case, perception, _ = workspace
    other = Project.objects.create(name="Other")
    assert client.get(reverse("webapp:panel_references", args=[other.id])).json()["references"] == []
    names = client.get(reverse("webapp:panel_references", args=[project.id])).json()["references"]
    assert {r["device_name"] for r in names} == set(NAMES)
    for corrected in (False, True):
        panel_id = "PNL-002" if corrected else "PNL-001"
        with patch("webapp.services.panels.run_inspection", side_effect=AssertionError("Unexpected ABBY")) as ai:
            ids = []
            for ref in refs:
                response = prepare(client, project, ref, case, panel=panel_id)
                assert response.status_code == 200, response.content
                ids.append(response.json()["draft_id"])
            ai.assert_not_called()
            assert prepare(client, project, refs[0], case, panel=panel_id).status_code == 400
            with patch("webapp.panel_views.panels.dispatch"):
                key = uuid4()
                response = start(client, project, ids, panel=panel_id, key=key)
                assert response.status_code == 200, response.content
                batch = PanelInspectionBatch.objects.get(pk=response.json()["batch_id"])
                assert start(client, project, ids, panel=panel_id, key=key).json()["batch_id"] == str(batch.id)
            assert batch.state == panels.B.QUEUED
            ai.assert_not_called()
        def process(image, name):
            assert InspectionDraft.objects.filter(batch=batch, state=panels.S.PROCESSING).exists()
            return perception(image)
        with patch("webapp.services.panels.run_inspection", side_effect=process) as ai:
            for draft_id in ids:
                panels.process_device(draft_id)
            assert ai.call_count == 4
        batch.refresh_from_db()
        assert batch.state == panels.B.READY
        if corrected:
            draft = InspectionDraft.objects.get(pk=ids[0])
            with patch("webapp.services.corrections.regenerate_overlay", return_value=b"overlay"):
                response = post_json(client, "inspection_correct", [draft.id],
                                     {"revision": draft.revision, "edits": {"U01": "-CORRECTED"}})
            assert response.status_code == 200, response.content
        queue = client.get(reverse("webapp:panel_queue")).json()["html"]
        assert "Submit for Comparison" in queue and "Open" in queue
        with patch("webapp.services.panels.run_inspection", side_effect=AssertionError("Unexpected ABBY")) as ai:
            response = post_json(client, "panel_submit", [batch.id], {})
            assert response.status_code == 200, response.content
            assert post_json(client, "panel_submit", [batch.id], {}).json() == response.json()
            ai.assert_not_called()
        records = list(Inspection.objects.filter(panel_batch=batch).order_by("submitted_at"))
        assert len(records) == 4
        assert ComparisonResult.objects.filter(inspection__panel_batch=batch).count() == 4
        assert all(r.comparison_status != "PENDING_COMPARISON" for r in records)
        for index, record in enumerate(records):
            assert record.golden_reference_id == refs[index].id
            assert record.metadata["review_information"]["associate_confirmed"] is False
            assert record.original_perception["upper"][0]["text"] != "-CORRECTED"
            if corrected and index == 0:
                assert record.perception["upper"][0]["text"] == "-CORRECTED"
                assert record.corrections[0]["new_reviewed_value"] == "-CORRECTED"
            else:
                assert record.perception == record.original_perception
                assert not record.corrections
            assert client.get(reverse("webapp:inspection_review", args=[record.id])).status_code == 200
        assert client.get(reverse("webapp:history")).status_code == 200


def test_subset_isolation_retry_and_atomic_publication(workspace):
    client, project, refs, case, perception, _ = workspace
    other_project = Project.objects.create(name="Other")
    assert prepare(client, other_project, refs[0], case).status_code == 400
    first = prepare(client, project, refs[0], case).json()["draft_id"]
    assert prepare(client, project, refs[1], case, panel="OTHER").status_code == 400
    assert prepare(client, project, refs[1], case, inspector="Other").status_code == 400
    second = prepare(client, project, refs[1], case).json()["draft_id"]
    other = Client()
    other.get(reverse("webapp:inspect"))
    assert start(other, project, [first, second]).status_code == 409
    assert other.get(reverse("webapp:inspection_draft_image", args=[first, "crop"])).status_code == 404
    with patch("webapp.panel_views.panels.dispatch"):
        response = start(client, project, [first, second])
    batch = PanelInspectionBatch.objects.get(pk=response.json()["batch_id"])
    InspectionDraft.objects.filter(pk=first).update(state=panels.S.PROCESSING, claim_token=uuid4(),
        claim_until=timezone.now() + timedelta(minutes=2))
    with patch("webapp.services.panels.load_settings", return_value=SimpleNamespace(
            total_deadline_s=120, max_concurrency=1)), patch("webapp.services.panels.run_inspection") as ai:
        panels.process_device(second)
        ai.assert_not_called()
    assert InspectionDraft.objects.get(pk=second).state == panels.S.QUEUED
    InspectionDraft.objects.filter(pk=first).update(state=panels.S.QUEUED, claim_token=None, claim_until=None)
    calls = []
    def fail_one(image, name):
        calls.append(1)
        if len(calls) == 2:
            raise TimeoutError()
        return perception(image)
    with patch("webapp.services.panels.run_inspection", side_effect=fail_one):
        panels.process_device(first)
        panels.process_device(second)
    batch.refresh_from_db()
    assert batch.state == panels.B.ERROR
    assert post_json(client, "panel_submit", [batch.id], {}).status_code == 409
    with patch("webapp.panel_views.panels.dispatch"):
        assert post_json(client, "panel_retry", [second], {}).status_code == 200
    with patch("webapp.services.panels.run_inspection", side_effect=perception):
        panels.process_device(second)
    batch.refresh_from_db()
    assert batch.state == panels.B.READY
    real_publish = panels.publish_inspection
    def fail_second(draft, **kwargs):
        if str(draft.id) == second:
            raise OSError("disk full")
        return real_publish(draft, **kwargs)
    with patch("webapp.services.panels.publish_inspection", side_effect=fail_second):
        assert post_json(client, "panel_submit", [batch.id], {}).status_code == 409
    assert not Inspection.objects.filter(panel_batch=batch).exists()
    assert InspectionDraft.objects.filter(batch=batch, state=panels.S.READY).count() == 2
    assert post_json(client, "panel_submit", [batch.id], {}).status_code == 200
    assert Inspection.objects.filter(panel_batch=batch).count() == 2


def test_replace_remove_archive_and_expired_claim(workspace):
    client, project, refs, case, perception, _ = workspace
    first = prepare(client, project, refs[0], case).json()["draft_id"]
    replacement = prepare(client, project, refs[0], case, replace=first).json()["draft_id"]
    assert InspectionDraft.objects.get(pk=first).state == panels.S.DISCARDED
    assert post_json(client, "panel_remove", [replacement], {}).status_code == 200
    assert InspectionDraft.objects.get(pk=replacement).state == panels.S.DISCARDED
    new = prepare(client, project, refs[0], case).json()["draft_id"]
    with patch("webapp.panel_views.panels.dispatch"):
        batch_id = start(client, project, [new]).json()["batch_id"]
    InspectionDraft.objects.filter(pk=new).update(state=panels.S.PROCESSING, claim_token=uuid4(),
        claim_until=timezone.now() - timedelta(seconds=1))
    with patch("webapp.services.panels.run_inspection", side_effect=perception) as ai:
        panels.process_device(new)
        panels.process_device(new)
        assert ai.call_count == 1
    project.is_archived = True
    project.save(update_fields=["is_archived"])
    assert post_json(client, "panel_submit", [batch_id], {}).status_code == 409
    assert client.get(reverse("webapp:panel_references", args=[project.id])).status_code == 404
    assert GoldenReference.objects.filter(project=project).count() == 4


def test_legacy_reference_uses_operator_name_without_rewriting_evidence(workspace):
    client, project, refs, case, perception, _ = workspace
    ref = refs[0]
    ref.device_name = "Old extracted name"
    ref.metadata["device_name"] = ref.device_name
    ref.metadata["perception"]["device"]["name"] = ref.device_name
    ref.metadata["original_perception"]["device"]["name"] = ref.device_name
    ref.original_metadata = ref.metadata["original_perception"]
    ref.save(update_fields=["device_name", "metadata", "original_metadata"])
    path = reference_file(ref.metadata_path)
    path.write_text(json.dumps(ref.metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    original_bytes = path.read_bytes()
    assert ref.registered_name == "VMR"
    names = client.get(reverse("webapp:panel_references", args=[project.id])).json()["references"]
    assert next(r["device_name"] for r in names if r["reference_id"] == str(ref.id)) == "VMR"
    draft_id = prepare(client, project, ref, case).json()["draft_id"]
    with patch("webapp.panel_views.panels.dispatch"):
        batch_id = start(client, project, [draft_id]).json()["batch_id"]
    with patch("webapp.services.panels.run_inspection", side_effect=perception):
        panels.process_device(draft_id)
    response = post_json(client, "panel_submit", [batch_id], {})
    assert response.status_code == 200, response.content
    record = ComparisonResult.objects.get(inspection_id=response.json()["inspection_ids"][0])
    assert record.result["device"]["expected"] == "VMR"
    assert record.result["device"]["observed"] == "VMR"
    assert record.result["device"]["status"] == "MATCH"
    assert path.read_bytes() == original_bytes


def test_invalid_reference_and_malformed_perception_retry(workspace):
    client, project, refs, case, perception, _ = workspace
    path = reference_file(refs[0].metadata_path)
    saved = path.read_bytes()
    path.write_bytes(b"invalid")
    assert prepare(client, project, refs[0], case).status_code == 400
    path.write_bytes(saved)
    draft_id = prepare(client, project, refs[0], case).json()["draft_id"]
    with patch("webapp.panel_views.panels.dispatch"):
        batch_id = start(client, project, [draft_id]).json()["batch_id"]
        queue = client.get(reverse("webapp:panel_queue")).json()["html"]
    assert "Queued" in queue and "0 of 1 devices processed" in queue
    with patch("webapp.services.panels.run_inspection", return_value=({"invalid": True}, None)):
        panels.process_device(draft_id)
    draft = InspectionDraft.objects.get(pk=draft_id)
    assert draft.state == panels.S.ERROR
    assert post_json(client, "panel_submit", [batch_id], {}).status_code == 409
    with patch("webapp.panel_views.panels.dispatch"):
        assert post_json(client, "panel_retry", [draft_id], {}).status_code == 200
    def uncertain(image, name):
        data, overlay = perception(image)
        data["status"] = "NEEDS_REVIEW"
        return data, overlay
    with patch("webapp.services.panels.run_inspection", side_effect=uncertain):
        panels.process_device(draft_id)
    draft.refresh_from_db()
    crop = draft_file(draft, draft.crop_image_path)
    saved_crop = crop.read_bytes()
    crop.write_bytes(b"damaged")
    assert post_json(client, "panel_submit", [batch_id], {}).status_code == 409
    draft.refresh_from_db()
    assert draft.state == panels.S.ERROR
    assert "integrity" in draft.last_error
    crop.write_bytes(saved_crop)
    with patch("webapp.panel_views.panels.dispatch"):
        assert post_json(client, "panel_retry", [draft_id], {}).status_code == 200
    with patch("webapp.services.panels.run_inspection", side_effect=uncertain):
        panels.process_device(draft_id)
    assert post_json(client, "panel_submit", [batch_id], {}).status_code == 200


def test_authenticated_owner_can_resume_in_new_session(workspace):
    _, project, refs, case, perception, _ = workspace
    users = get_user_model()
    owner = users.objects.create_user(username="owner")
    other = users.objects.create_user(username="other")
    for user in (owner, other):
        ProjectAccess.objects.create(project=project, user=user, role=ProjectAccess.Role.ASSOCIATE)
    with override_settings(PANELSIGHT_REQUIRE_AUTH=True):
        original, resumed, stranger = Client(), Client(), Client()
        for client, user in ((original, owner), (resumed, owner), (stranger, other)):
            client.force_login(user)
            assert client.get(reverse("webapp:inspect")).status_code == 200
        draft_id = prepare(original, project, refs[0], case).json()["draft_id"]
        with patch("webapp.panel_views.panels.dispatch"):
            batch_id = start(original, project, [draft_id]).json()["batch_id"]
        assert stranger.post(reverse("webapp:panel_resume", args=[batch_id])).status_code == 404
        with patch("webapp.panel_views.panels.dispatch"):
            assert "Resume previous panels" in resumed.get(reverse("webapp:inspect")).content.decode()
        assert resumed.post(reverse("webapp:panel_resume", args=[batch_id])).status_code == 302
        assert original.get(reverse("webapp:inspection_draft_image", args=[draft_id, "crop"])).status_code == 404
        assert resumed.get(reverse("webapp:inspection_draft_image", args=[draft_id, "crop"])).status_code == 200
        with patch("webapp.services.panels.run_inspection", side_effect=perception):
            panels.process_device(draft_id)
        for route in ("panel_device_output", "panel_thumbnail"):
            assert stranger.get(reverse("webapp:" + route, args=[draft_id])).status_code == 404
            assert resumed.get(reverse("webapp:" + route, args=[draft_id])).status_code == 200
        draft = InspectionDraft.objects.get(pk=draft_id)
        with patch("webapp.services.corrections.regenerate_overlay", return_value=b"overlay"):
            response = post_json(resumed, "inspection_correct", [draft.id],
                                 {"revision": draft.revision, "edits": {"U01": "-RESUMED"}})
        assert response.status_code == 200, response.content
        assert post_json(resumed, "panel_submit", [batch_id], {}).status_code == 200
        assert post_json(original, "panel_submit", [batch_id], {}).status_code == 404


def test_queue_progress_attention_order_and_authorized_lazy_evidence(workspace):
    client, project, refs, case, perception, _ = workspace
    ids = [prepare(client, project, ref, case).json()["draft_id"] for ref in refs]
    queue_url = reverse("webapp:panel_queue")
    with patch("webapp.panel_views.panels.dispatch"), patch("webapp.panel_views.panels.resume_comparisons"):
        batch_id = start(client, project, ids).json()["batch_id"]
        initial = client.get(queue_url).json()
        assert "0 of 4 devices processed" in initial["html"]
        assert "Queued" in initial["html"]
        assert client.get(queue_url, {"signature": initial["signature"]}).json().keys() == {"ok", "signature"}

        with patch("webapp.services.panels.run_inspection", side_effect=perception):
            for draft_id in ids[:3]:
                panels.process_device(draft_id)
        for draft_id, observation in ((ids[1], {"status": "ambiguous", "needs_review": True}),
                                      (ids[2], {"status": "occluded", "needs_review": True})):
            draft = InspectionDraft.objects.get(pk=draft_id)
            draft.perception["status"] = "NEEDS_REVIEW"
            draft.perception["upper"][0].update(observation)
            draft.save(update_fields=["perception"])
        partial = client.get(queue_url, {"status": "processing"}).json()
        assert "3 of 4 devices processed" in partial["html"]
        assert partial["signature"] != initial["signature"]
        with patch("webapp.services.panels.run_inspection", side_effect=TimeoutError()):
            panels.process_device(ids[3])
        data = client.get(queue_url, {"status": "attention", "q": "pnl-001"}).json()
        assert "Incomplete evidence" in data["html"]
        assert "Processing Error" in data["html"] and "Retry device" in data["html"]
        positions = [data["html"].index('data-device="' + ids[i] + '"') for i in (3, 1, 2, 0)]
        assert positions == sorted(positions)
        assert "data-panel-svg" not in data["html"]
        assert "No matching panels" in client.get(queue_url, {"q": "missing"}).json()["html"]
        assert "No matching panels" in client.get(queue_url, {"status": "ready"}).json()["html"]
        assert "Total Panels</small><strong>1</strong>" in data["summary"]
        assert post_json(client, "panel_submit", [batch_id], {}).status_code == 409

    draft = InspectionDraft.objects.get(pk=ids[0])
    before = draft.original_perception.copy()
    detail_url = reverse("webapp:panel_device_output", args=[draft.id])
    thumb_url = reverse("webapp:panel_thumbnail", args=[draft.id])
    detail = client.get(detail_url).json()
    assert detail["revision"] == draft.revision
    assert 'data-box="U01"' in detail["html"] and 'data-select-observation="U01"' in detail["html"]
    assert 'x="276"' in detail["html"] and "Coordinates" in detail["html"]
    assert "/image/annotated/" in detail["html"]
    annotated = client.get(reverse("webapp:inspection_draft_image", args=[draft.id, "annotated"]))
    assert annotated.status_code == 200 and annotated["Content-Type"] == "image/jpeg"
    with Image.open(io.BytesIO(annotated.content)) as image:
        assert image.size == (900, 600)
    thumb = client.get(thumb_url)
    assert thumb["Content-Type"] == "image/jpeg"
    with Image.open(io.BytesIO(thumb.content)) as image:
        assert image.width <= 160 and image.height <= 110
    assert client.get(thumb_url, HTTP_IF_NONE_MATCH=thumb["ETag"]).status_code == 304
    stranger = Client()
    stranger.get(reverse("webapp:inspect"))
    assert stranger.get(detail_url).status_code == 404
    assert stranger.get(thumb_url).status_code == 404
    draft.refresh_from_db()
    assert draft.original_perception == before


def test_queue_is_bounded_and_search_distinguishes_attempts(workspace):
    client, project, _, _, _, _ = workspace
    key = client.session.session_key
    PanelInspectionBatch.objects.bulk_create([
        PanelInspectionBatch(request_key=uuid4(), session_key=key, project=project,
                             panel_id="REPEATED" if i < 2 else f"PANEL-{i:03}", inspector_name="Inspector")
        for i in range(25)
    ])
    queue_url = reverse("webapp:panel_queue")
    with patch("webapp.panel_views.panels.dispatch"), patch("webapp.panel_views.panels.resume_comparisons"):
        first = client.get(queue_url).json()
        second = client.get(queue_url, {"page": 2}).json()
        filtered = client.get(queue_url, {"q": "repeated"}).json()
    assert first["html"].count("data-panel=") == 20
    assert second["html"].count("data-panel=") == 5 and second["page"] == 2
    assert filtered["html"].count("data-panel=") == 2
    assert "Next" in first["pages"] and "Previous" in second["pages"]
    assert PanelInspectionBatch.objects.filter(project=project, session_key=key).count() == 25


def test_dispatch_recovers_batch_after_last_device_was_saved(workspace):
    client, project, refs, case, perception, _ = workspace
    draft_id = prepare(client, project, refs[0], case).json()["draft_id"]
    with patch("webapp.panel_views.panels.dispatch"):
        batch_id = start(client, project, [draft_id]).json()["batch_id"]
    with patch("webapp.services.panels.run_inspection", side_effect=perception):
        panels.process_device(draft_id)
    PanelInspectionBatch.objects.filter(pk=batch_id).update(state=panels.B.PROCESSING)
    panels.dispatch(batch_id)
    assert PanelInspectionBatch.objects.get(pk=batch_id).state == panels.B.READY


def test_submission_compares_asynchronously_and_results_remain_linked(workspace):
    client, project, refs, case, perception, _ = workspace
    ids = [prepare(client, project, ref, case).json()["draft_id"] for ref in refs]
    with patch("webapp.panel_views.panels.dispatch"):
        batch_id = start(client, project, ids).json()["batch_id"]
    with patch("webapp.services.panels.run_inspection", side_effect=perception):
        for draft_id in ids:
            panels.process_device(draft_id)
    entered, release = threading.Event(), threading.Event()
    compare = panels.compare_and_verify_safely

    def blocked_compare(inspection_id):
        entered.set()
        if not release.wait(10):
            raise TimeoutError("Test comparison was not released")
        return compare(inspection_id)

    submit_url = reverse("webapp:panel_submit", args=[batch_id])
    queue_url = reverse("webapp:panel_queue")
    with patch("webapp.services.panels.compare_and_verify_safely", side_effect=blocked_compare):
        try:
            response = client.post(submit_url, "{}", content_type="application/json")
            assert response.status_code == 200, response.content
            assert entered.wait(5)
            with patch("webapp.panel_views.panels.dispatch"), patch("webapp.panel_views.panels.resume_comparisons"):
                queue = client.get(queue_url).json()
                comparing = queue["html"]
                assert "Processing</small><strong>1</strong>" in queue["summary"]
                assert "Submitted</small><strong>0</strong>" in queue["summary"]
                assert "No matching panels" in client.get(queue_url, {"status": "submitted"}).json()["html"]
            assert "Comparing" in comparing and "View Results" not in comparing
            again = client.post(submit_url, "{}", content_type="application/json")
            assert again.json() == response.json()
            assert Inspection.objects.filter(panel_batch_id=batch_id).count() == 4
        finally:
            release.set()
            panels.wait_for_workers()
    with patch("webapp.panel_views.panels.dispatch"), patch("webapp.panel_views.panels.resume_comparisons"):
        completed = client.get(queue_url, {"status": "submitted"}).json()["html"]
    assert "View Results" in completed and "project=" in completed and "panel=PNL-001" in completed
    assert ComparisonResult.objects.filter(inspection__panel_batch_id=batch_id).count() == 4
    Inspection.objects.filter(panel_batch_id=batch_id).update(comparison_status=Inspection.ComparisonStatus.ERROR)
    with patch("webapp.panel_views.panels.dispatch"), patch("webapp.panel_views.panels.resume_comparisons"):
        error = client.get(queue_url, {"status": "attention"}).json()["html"]
    assert "Comparison could not be completed." in error and "Retry" in error
