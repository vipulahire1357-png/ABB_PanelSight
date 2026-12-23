"""Trace manually annotated photo crops through the application using a scripted provider."""
from tests.auth_helpers import admin_client
from collections import Counter
import io
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image, ImageDraw, ImageFilter, ImageOps
import pytest

from inspection_engine import AdvancedInspectionEngine
from inspection_engine.annotation import draw_box
from webapp.models import ComparisonResult, GenerationDraft, GoldenReference, Inspection, InspectionDraft, Project
from webapp.services.storage import reference_path
from .conftest import FakeClient
from .test_hierarchical_reference import assert_verified, post_json, review_payload


@pytest.fixture(autouse=True)
def historical_reference_mode():
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=False):
        yield

ROOT = Path(__file__).resolve().parents[1]
ANNOTATIONS = json.loads((ROOT / "tests/fixtures/panel_photo_annotations.json").read_text(encoding="utf-8"))
CASES = ("terminal", "fuses", "mcb")


def provider_response(case):
    width, height = case["thumbnail"]

    def box(xyxy):
        x0, y0, x1, y1 = xyxy
        return [y0 * 1000 / height, x0 * 1000 / width, y1 * 1000 / height, x1 * 1000 / width]

    def ferrules(items):
        return [{"text": text, "box": box(bounds), "status": "ok" if text else "unreadable", "candidates": []}
                for text, bounds in items]

    devices = []
    for d in case["devices"]:
        devices.append({
            "type": case["type"], "box": box(d["body"]), "fraction": 1.0, "visibility": "visible",
            "boundary": "clear", "boundary_evidence": case["boundary_evidence"],
            "label": {"text": d["id"], "box": box(d["label"]), "status": "ok", "candidates": [],
                      "visibility": "present", "area": "visible", "absence_evidence": False},
            "upper": ferrules(d["upper"]), "lower": ferrules(d["lower"]), "unassigned": [],
            "rows": {"upper": "present", "lower": "present"},
        })
    return {"devices": devices, "unassigned": [], "issues": []}


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("case_name", CASES)
def test_reviewed_photo_evidence_survives_generation_and_storage(tmp_path, case_name):
    case = ANNOTATIONS[case_name]
    with Image.open(ROOT / "assets" / case["asset"]) as source:
        crop = ImageOps.exif_transpose(source).convert("RGB").crop(tuple(case["crop"]))
    stream = io.BytesIO()
    crop.save(stream, format="PNG")
    fake = FakeClient(provider_response(case))
    project = Project.objects.create(name="Photo " + case_name)
    client = admin_client()
    client.get(reverse("webapp:setup"))
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)), \
            patch("inspection_engine.annotation.draw_box", wraps=draw_box) as boxes:
        generated = client.post(reverse("webapp:generate"), {
            "project_id": str(project.id), "device_name": "Photo assembly", "admin_name": "Admin",
            "description": "", "generation_key": str(uuid4()),
            "crop": json.dumps({"x": 0, "y": 0, "width": crop.width, "height": crop.height}),
            "image": SimpleUploadedFile("crop.png", stream.getvalue(), content_type="image/png"),
        })
        assert generated.status_code == 200, generated.content
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        assert draft.perception["status"] != "ERROR", draft.perception.get("error")
        assert json.loads(draft.perception["raw_provider_evidence"]["text"]) == fake.primary
        actual = draft.perception["devices"]
        assert [d["device_id"]["text"] for d in actual] == [d["id"] for d in case["devices"]]
        for d, expected in zip(actual, case["devices"]):
            for row in ("upper", "lower"):
                assert Counter(o["text"] for o in d[row]) == Counter(text for text, _ in expected[row])
                assert all(o["parent_device_id"] == d["obs_id"] for o in d[row])
            for obs in [d["device_id"], *d["upper"], *d["lower"]]:
                assert any(call.args[1] == obs["box_px"] for call in boxes.call_args_list)
        assert all(any(call.args[1] == d["device"]["box_px"] for call in boxes.call_args_list) for d in actual)
        if case_name == "fuses":
            review_obscured_ferrule(client, draft)
        submitted = post_json(client, "submit", [draft.id], review_payload(draft.perception))
        assert submitted.status_code == 200, submitted.content
        reference = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        assert reference.metadata["perception"] == draft.perception
        assert_verified(reference, reference, "reference")
        boxes.reset_mock()
        generated = client.post(reverse("webapp:inspection_generate"), {
            "project_id": str(project.id), "panel_id": "P-1", "golden_reference_id": str(reference.id),
            "associate_name": "Inspector", "generation_key": str(uuid4()),
            "crop": json.dumps({"x": 0, "y": 0, "width": crop.width, "height": crop.height}),
            "image": upload_crop(crop),
        })
        assert generated.status_code == 200, generated.content
        inspected = InspectionDraft.objects.get(pk=generated.json()["draft_id"])
        assert json.loads(inspected.perception["raw_provider_evidence"]["text"]) == fake.primary
        assert [d["device_id"]["text"] for d in inspected.perception["devices"]] == [d["id"] for d in case["devices"]]
        for device in inspected.perception["devices"]:
            for obs in [device["device"], device["device_id"], *device["upper"], *device["lower"]]:
                assert any(call.args[1] == obs["box_px"] for call in boxes.call_args_list)
        submitted = post_json(client, "inspection_submit", [inspected.id], {"revision": 1, "confirmed": True})
        assert submitted.status_code == 200, submitted.content
        record = Inspection.objects.get(source_draft=inspected)
        assert record.perception == inspected.perception
        assert record.metadata["perception"] == inspected.perception
        class_folder = reference_path(project.name, str(project.folder_id), reference.device_class, str(reference.id))
        with Image.open(class_folder / record.annotated_image_path) as annotation:
            assert annotation.size == crop.size
        assert len(fake.calls) == 2


def upload_crop(image):
    data = io.BytesIO()
    image.save(data, format="PNG")
    return SimpleUploadedFile("crop.png", data.getvalue(), content_type="image/png")


def review_obscured_ferrule(client, draft):
    # A synthetic reviewer value lets the reference workflow continue after the photo's
    # obscured suffix correctly blocks submission.
    assert post_json(client, "submit", [draft.id], review_payload(draft.perception)).status_code == 422
    unresolved = draft.perception["devices"][-1]["lower"][0]
    assert unresolved["text"] is None and unresolved["status"] == "unreadable"
    correction = post_json(client, "correct", [draft.id], {"revision": 1, "edits": {
        unresolved["obs_id"]: {"text": "TEST-REVIEWED", "status": "ok"}}})
    assert correction.status_code == 200, correction.content
    draft.refresh_from_db()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("label_state", ["missing", "unreadable"])
def test_photo_label_variants_are_reported_without_losing_ferrules(tmp_path, label_state):
    case = ANNOTATIONS["fuses"]
    with Image.open(ROOT / "assets" / case["asset"]) as source:
        original = ImageOps.exif_transpose(source).convert("RGB").crop(tuple(case["crop"]))
    altered = original.copy()
    thumb_w, thumb_h = case["thumbnail"]
    x0, y0, x1, y1 = case["devices"][1]["label"]
    bounds = (round(x0 * altered.width / thumb_w), round(y0 * altered.height / thumb_h),
              round(x1 * altered.width / thumb_w), round(y1 * altered.height / thumb_h))
    if label_state == "missing":
        ImageDraw.Draw(altered).rectangle(bounds, fill=(170, 170, 170))
    else:
        altered.paste(altered.crop(bounds).filter(ImageFilter.GaussianBlur(35)), bounds)

    def crop_fields(image):
        return {"crop": json.dumps({"x": 0, "y": 0, "width": image.width, "height": image.height}),
                "image": upload_crop(image)}

    project = Project.objects.create(name="Photo labels " + label_state)
    client = admin_client()
    client.get(reverse("webapp:setup"))
    fake = FakeClient(provider_response(case))
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = client.post(reverse("webapp:generate"), {
            "project_id": str(project.id), "device_name": "Fuses", "admin_name": "Admin",
            "description": "", "generation_key": str(uuid4()), **crop_fields(original),
        })
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        review_obscured_ferrule(client, draft)
        submitted = post_json(client, "submit", [draft.id], review_payload(draft.perception))
        assert submitted.status_code == 200, submitted.content
        ref = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        altered_response = provider_response(case)
        label = altered_response["devices"][1]["label"]
        label["text"] = None
        label["status"] = "unavailable" if label_state == "missing" else "unreadable"
        if label_state == "missing":
            label.update(box=None, visibility="absent", area="visible", absence_evidence=True)
        fake.primary = altered_response
        generated = client.post(reverse("webapp:inspection_generate"), {
            "project_id": str(project.id), "panel_id": "P-1", "golden_reference_id": str(ref.id),
            "associate_name": "Inspector", "generation_key": str(uuid4()), **crop_fields(altered),
        })
        inspected = InspectionDraft.objects.get(pk=generated.json()["draft_id"])
        submitted = post_json(client, "inspection_submit", [inspected.id], {"revision": 1, "confirmed": True})
        assert submitted.status_code == 200, submitted.content
        record = Inspection.objects.get(source_draft=inspected)
        report = ComparisonResult.objects.get(inspection=record).result
        assert len(record.perception["devices"]) == 5
        assert record.perception["devices"][1]["upper"][0]["text"] == "-F202-1"
        assert record.perception["devices"][1]["lower"][0]["text"] == "-F202-2"
        if label_state == "missing":
            assert any(f["code"] == "MISSING_DEVICE_LABEL" and f["inspection_device_obs_id"] == "D02"
                       for f in report["findings"])
        else:
            assert not any(f["category"] == "defect" for f in report["findings"])
            assert any(f["code"] == "INSPECTION_INCOMPLETE" and f["inspection_device_obs_id"] == "D02"
                       and f["supporting_evidence"].get("diagnostic_code") == "UNREADABLE_DEVICE_LABEL"
                       for f in report["findings"])
        assert len(fake.calls) == 2
