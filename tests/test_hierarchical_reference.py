"""Offline regression tests for hierarchical Golden References and their consumers."""
from tests.auth_helpers import admin_client
from copy import deepcopy
import json
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
import pytest

from inspection_engine import AdvancedInspectionEngine
from webapp.models import ComparisonResult, GenerationDraft, GoldenReference, Inspection, InspectionDraft, Project
from webapp.services.hierarchy import validate_reviewed
from webapp.services.history import file_spec, open_verified
from webapp.services.inspections import get_reference_binding
from webapp.services import panels
from webapp.services.storage import draft_path
from .conftest import FakeClient
from .test_advanced_validation import png
from .test_advanced_perception import absent, device, response
from .test_inspections import make_reference

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def phase4_reference_mode():
    """Exercise historical v1 hierarchical references without a Phase 5 signature."""
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=False):
        yield


def groups(labels, kind, missing=None):
    result = []
    step = 950 // max(1, len(labels))
    for index, label in enumerate(labels):
        x = 10 + index * step
        d = device(label, x, type=kind)
        d["box"] = [300, x, 700, x + step - 10]
        d["label"]["box"] = [450, x + 5, 500, x + step - 15]
        d["upper"][0].update(text=f"-{label}-1", box=[100, x + 5, 200, x + step - 15])
        d["lower"][0].update(text=f"-{label}-2", box=[800, x + 5, 900, x + step - 15])
        if label == missing:
            d["label"] = absent()
        result.append(d)
    return result


def post_json(client, route, args, payload):
    return client.post(reverse("webapp:" + route, args=args), json.dumps(payload), content_type="application/json")


def generate(client, project, name, image):
    return client.post(reverse("webapp:generate"), {
        "project_id": str(project.id), "device_name": name, "admin_name": "Admin", "description": "",
        "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}), "generation_key": str(uuid4()),
        "image": SimpleUploadedFile("crop.png", image, content_type="image/png"),
    })


def review_payload(perception):
    return {"confirmed": True, "reviewed_devices": [d["obs_id"] for d in
            perception["devices"] + perception["partial_devices"]], "reviewed_unassigned": True}


def assert_verified(reference, record, kind):
    for role in ("metadata", "canonical", "annotated", "source"):
        stream, _ = open_verified(file_spec(reference, record, kind, role))
        with stream:
            assert stream.read(1)


@pytest.mark.parametrize(("kind", "labels", "missing"), [
    ("mcb", ["FCM10"], None),
    ("terminal_block", ["X1", "X2", "X9"], None),
    ("fuse", ["F201", "F202", "F203", "F204", "F205"], None),
])
def test_reference_round_trip(tmp_path, kind, labels, missing):
    image = png()
    fake = FakeClient(response(*groups(labels, kind, missing)))
    project = Project.objects.create(name="Hierarchy " + kind)
    client = admin_client()
    client.get(reverse("webapp:setup"))
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Registered assembly", image)
        assert generated.status_code == 200, generated.content
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        assert draft.state == "ready", draft.perception
        assert len(fake.calls) == 1
        assert draft.perception["schema_version"] == "panelsight.perception.v2"
        devices = draft.perception["devices"]
        assert len(devices) == len(labels)
        assert [d["device_id"]["text"] for d in devices] == [None if x == missing else x for x in labels]
        if missing:
            assert devices[1]["device_id"]["label_visibility"] == "absent"
            assert "NO_LABEL" in devices[1]["device_id"]["issues"]
        for d, label in zip(devices, labels):
            assert d["device"]["box_valid"]
            assert d["upper"][0]["text"] == f"-{label}-1"
            assert d["lower"][0]["text"] == f"-{label}-2"
            assert d["upper"][0]["parent_device_id"] == d["obs_id"] == d["lower"][0]["parent_device_id"]
        page = client.get(reverse("webapp:setup"), {"project": str(project.id)})
        assert page.status_code == 200
        for d in devices:
            assert d["obs_id"] in page.content.decode()
        assert page.content.count(b'data-reference-image-review') == 1
        assert client.get(reverse("webapp:draft_image", args=[draft.id, "annotated"])).status_code == 200
        assert post_json(client, "submit", [draft.id], {"confirmed": False}).status_code == 422

        # Correct a specific observation without altering any other device or the primary evidence.
        target = devices[-1]["upper"][0]["obs_id"]
        bad = post_json(client, "correct", [draft.id], {"revision": 1, "edits": {target: {"box_px": [1, 2, 3, 4]}}})
        assert bad.status_code == 400
        edited = post_json(client, "correct", [draft.id], {"revision": 1, "edits": {
            target: {"text": "-CORRECTED", "status": "ok"}}})
        assert edited.status_code == 200, edited.content
        draft.refresh_from_db()
        assert draft.original_perception["devices"][-1]["upper"][0]["text"] == f"-{labels[-1]}-1"
        assert draft.perception["devices"][-1]["upper"][0]["text"] == "-CORRECTED"
        assert draft.corrections[0]["obs_id"] == target
        assert post_json(client, "correct", [draft.id], {"revision": 1, "edits": {}}).status_code == 409
        validate_reviewed(draft.original_perception, draft.perception, draft.corrections)
        changed_geometry = deepcopy(draft.perception)
        changed_geometry["devices"][0]["device"]["box_px"][0] += 1
        with pytest.raises(ValueError):
            validate_reviewed(draft.original_perception, changed_geometry, draft.corrections)

        submitted = post_json(client, "submit", [draft.id], {})
        assert submitted.status_code == 200, submitted.content
        ref = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        binding = get_reference_binding(project.id, ref.id)
        assert binding.metadata == ref.metadata
        assert ref.metadata["metadata_schema_version"] == "panelsight.golden_reference.v2"
        assert ref.registered_name == "Registered assembly"
        assert ref.metadata["perception"] == draft.perception
        assert ref.original_metadata == draft.original_perception
        assert len(ref.metadata["perception"]["devices"]) == len(labels)
        assert_verified(ref, ref, "reference")
        assert len(fake.calls) == 1


def test_zero_devices_and_invalid_evidence_cannot_submit(tmp_path):
    project = Project.objects.create(name="Empty")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    fake = FakeClient(response())
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Empty crop", png())
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        assert draft.perception["devices"] == []
        submitted = post_json(client, "submit", [draft.id], {"confirmed": True, "reviewed_devices": []})
        assert submitted.status_code == 422
        assert not GoldenReference.objects.exists()


def test_hierarchical_inspection_history_and_comparison(tmp_path):
    project = Project.objects.create(name="Inspection hierarchy")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    fake = FakeClient(response(*groups(["X1", "X2", "X9"], "terminal_block")))
    image = png()
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Terminal assembly", image)
        ref_draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        submitted = post_json(client, "submit", [ref_draft.id], review_payload(ref_draft.perception))
        assert submitted.status_code == 200, submitted.content
        ref = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        generated = client.post(reverse("webapp:inspection_generate"), {
            "project_id": str(project.id), "panel_id": "PNL-01", "golden_reference_id": str(ref.id),
            "associate_name": "Inspector", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "generation_key": str(uuid4()), "image": SimpleUploadedFile("panel.png", image, content_type="image/png"),
        })
        assert generated.status_code == 200, generated.content
        draft = InspectionDraft.objects.get(pk=generated.json()["draft_id"])
        assert draft.state == InspectionDraft.State.READY
        assert len(fake.calls) == 2
        target = draft.perception["devices"][1]["lower"][0]["obs_id"]
        edited = post_json(client, "inspection_correct", [draft.id], {"revision": 1, "edits": {target: "-X2-22"}})
        assert edited.status_code == 200, edited.content
        submitted = post_json(client, "inspection_submit", [draft.id], {"revision": 2, "confirmed": True})
        assert submitted.status_code == 200, submitted.content
        record = Inspection.objects.get(source_draft=draft)
        assert record.metadata["metadata_schema_version"] == "panelsight.inspection.v2"
        assert len(record.perception["devices"]) == 3
        assert record.device_id == ""
        assert record.device_name == "Terminal assembly"
        assert record.perception["devices"][1]["lower"][0]["text"] == "-X2-22"
        assert record.original_perception["devices"][1]["lower"][0]["text"] == "-X2-2"
        assert record.comparison_status in (Inspection.ComparisonStatus.PASS, Inspection.ComparisonStatus.FAIL, Inspection.ComparisonStatus.INCOMPLETE)
        comparison = ComparisonResult.objects.get(inspection=record)
        assert comparison.result["schema_version"] == "panelsight.hierarchical_comparison.v4"
        assert comparison.result["summary"]["inspection_devices"] == 3
        assert_verified(ref, record, "inspection")
        review = client.get(reverse("webapp:inspection_review", args=[record.id]))
        assert review.status_code == 200
        assert b"Device comparison" in review.content
        assert b"-X2-22" in review.content and b"X9" in review.content
        assert client.get(reverse("webapp:history")).status_code == 200
        assert len(fake.calls) == 2


def test_existing_v1_reference_still_loads(tmp_path):
    project = Project.objects.create(name="Legacy")
    with override_settings(REFERENCE_ROOT=tmp_path / "references"):
        ref = make_reference(project, tmp_path / "references")
        binding = get_reference_binding(project.id, ref.id)
        assert binding.metadata["metadata_schema_version"] == "panelsight.golden_reference.v1"
        assert binding.metadata["perception"]["device_id"]["text"]


def test_panel_queue_preserves_hierarchy_and_history(tmp_path):
    project = Project.objects.create(name="Panel queue")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    fake = FakeClient(response(*groups(["F201", "F202", "F203", "F204", "F205"], "fuse")))
    image = png()
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Fuse assembly", image)
        ref_draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        submitted = post_json(client, "submit", [ref_draft.id], review_payload(ref_draft.perception))
        assert submitted.status_code == 200, submitted.content
        ref = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        prepared = client.post(reverse("webapp:panel_prepare"), {
            "project_id": str(project.id), "panel_id": "PNL-02", "inspector_name": "Inspector",
            "reference_id": str(ref.id), "request_key": str(uuid4()),
            "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "image": SimpleUploadedFile("panel.png", image, content_type="image/png"),
        })
        assert prepared.status_code == 200, prepared.content
        draft_id = prepared.json()["draft_id"]
        with patch("webapp.panel_views.panels.dispatch"):
            started = post_json(client, "panel_start", [project.id], {
                "panel_id": "PNL-02", "inspector_name": "Inspector",
                "request_key": str(uuid4()), "draft_ids": [draft_id],
            })
        assert started.status_code == 200, started.content
        batch_id = started.json()["batch_id"]
        panels.process_device(draft_id)
        draft = InspectionDraft.objects.get(pk=draft_id)
        assert draft.state == InspectionDraft.State.READY, draft.last_error
        assert len(fake.calls) == 2
        output = client.get(reverse("webapp:panel_device_output", args=[draft.id]))
        assert output.status_code == 200
        for d in draft.perception["devices"]:
            assert d["obs_id"] in output.json()["html"]
            assert d["device_id"]["text"] in output.json()["html"]
        target = draft.perception["devices"][3]["upper"][0]["obs_id"]
        edited = post_json(client, "inspection_correct", [draft.id], {"revision": draft.revision,
                                                                   "edits": {target: "-F204-11"}})
        assert edited.status_code == 200, edited.content
        with patch("webapp.panel_views.panels.resume_comparisons"):
            submitted = post_json(client, "panel_submit", [batch_id], {})
        assert submitted.status_code == 200, submitted.content
        record = Inspection.objects.get(pk=submitted.json()["inspection_ids"][0])
        from webapp.services.comparison import compare_inspection
        comparison = compare_inspection(record.id)
        assert comparison.schema_version == "panelsight.hierarchical_comparison.v4"
        assert comparison.summary.inspection_devices == 5
        record.refresh_from_db()
        assert record.perception["devices"][3]["upper"][0]["text"] == "-F204-11"
        assert len(record.perception["devices"]) == 5
        assert_verified(ref, record, "inspection")
        assert len(fake.calls) == 2


def test_corrupt_geometry_and_crop_are_rejected(tmp_path):
    project = Project.objects.create(name="Integrity")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    data = groups(["X1", "X2"], "terminal_block")
    data[1]["box"] = [900, 500, 200, 600]
    fake = FakeClient(response(*data))
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Invalid geometry", png())
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        rejected = post_json(client, "submit", [draft.id], review_payload(draft.perception))
        assert rejected.status_code == 422, rejected.content
        assert not GoldenReference.objects.exists()
        # Even a schema-valid mutation of reviewed evidence must match the primary audit.
        changed = deepcopy(draft.perception)
        changed["devices"][0]["device"]["box_px"][0] += 1
        GenerationDraft.objects.filter(pk=draft.id).update(perception=changed)
        rejected = post_json(client, "submit", [draft.id], review_payload(changed))
        assert rejected.status_code == 422
        assert not GoldenReference.objects.exists()
        fake.primary = response(*groups(["X1", "X2"], "terminal_block"))
        generated = generate(client, project, "Changed crop", png())
        valid = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        crop = draft_path(valid.crop_image_path)
        crop.write_bytes(crop.read_bytes() + b"changed")
        rejected = post_json(client, "submit", [valid.id], review_payload(valid.perception))
        assert rejected.status_code == 409
        assert not GoldenReference.objects.exists()
