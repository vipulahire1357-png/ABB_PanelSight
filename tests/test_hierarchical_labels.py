"""Offline label decisions and evidence tracing through the application."""
from tests.auth_helpers import admin_client
import json
import io
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
import numpy as np
from PIL import Image
import pytest

from inspection_engine import AdvancedInspectionEngine
from inspection_engine.annotation import COLOR_DEFECT, annotate_v2, draw_box
from inspection_engine.v2_schemas import PerceptionV2
from webapp.models import ComparisonResult, GenerationDraft, GoldenReference, Inspection, InspectionDraft, Project
from .conftest import FakeClient
from .test_advanced_perception import absent, label, response
from .test_advanced_validation import png
from .test_hierarchical_reference import generate, groups, post_json, review_payload
from .test_inspections import make_reference

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def historical_reference_mode():
    with override_settings(PANELSIGHT_REQUIRE_WIRING_SIGNATURE=False):
        yield


def test_preview_ignore_regions_reach_primary_and_remain_audited():
    from adaptive_verification.inspection_summary import ExclusionRegion, SummaryConfig
    from adaptive_verification.validation import run_validation
    from inspection_engine import Settings
    from inspection_engine.coordinates import pixels_to_ai
    from inspection_engine.prompts import hierarchical_prompt

    fake = FakeClient(response(*groups(["X1", "X2"], "terminal_block")))
    region = ExclusionRegion(name="rail", box_px=(0, 510, 900, 590), reason="Rail strip", kind="rail_strip")
    config = SummaryConfig(ignore_regions=(region,))
    run = run_validation(png(), settings=Settings(), client=fake, summary_config=config)
    box = tuple(pixels_to_ai(region.box_px, 900, 600))
    assert fake.calls[0]["text"] == hierarchical_prompt("auto", 0.75, (box,))
    assert "retain physically supported targets" in fake.calls[0]["text"]
    assert run.summary.config.ignore_regions == (region,)
    assert len(run.inspection.primary.perception.devices) == 2

    invalid = SummaryConfig(ignore_regions=(region.model_copy(update={"box_px": (0, 0, 901, 20)}),))
    fake.calls.clear()
    with pytest.raises(ValueError, match="exceeds the crop"):
        run_validation(png(), settings=Settings(), client=fake, summary_config=invalid)
    assert not fake.calls


def test_reference_image_review_preserves_unresolved_labels(tmp_path):
    project = Project.objects.create(name="Label reference")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    data = groups(["X1", "X2", "X9"], "terminal_block", missing="X2")
    data[2]["label"] = label(None, [450, 650, 500, 900], status="unreadable")
    fake = FakeClient(response(*data))
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Assembly", png())
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        assert json.loads(draft.perception["raw_provider_evidence"]["text"]) == fake.primary
        assert len(draft.perception["devices"]) == 3
        rejected = post_json(client, "submit", [draft.id], review_payload(draft.perception))
        assert rejected.status_code == 422
        assert any("Missing device label on D02" in e for e in rejected.json()["errors"])
        assert any("D03-ID" in e for e in rejected.json()["errors"])
        assert not GoldenReference.objects.exists()
        page = client.get(reverse("webapp:setup"), {"project": str(project.id)})
        assert b"MISSING DEVICE LABEL" not in page.content
        proposal = page.context["wiring_proposal"]
        submitted = post_json(client, "submit", [draft.id], {"wiring_approval": {
            "token": proposal["token"], "image_reviewed": True}})
        assert submitted.status_code == 200, submitted.content
        reference = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        signature = reference.metadata["phase5"]["wiring_signature"]
        assert signature["devices"][1]["label"]["state"] == "unresolved"
        assert signature["devices"][2]["label"]["state"] == "unresolved"
        assert not signature["approval"]["completeness_confirmed"]
        p = PerceptionV2.model_validate(draft.perception)
        with patch("inspection_engine.annotation.draw_box", wraps=draw_box) as boxes:
            annotate_v2(np.zeros((600, 900, 3), dtype=np.uint8), p)
        assert any(call.args[1] == p.devices[1].device.box_px and call.args[2] == COLOR_DEFECT
                   for call in boxes.call_args_list)
        assert len(fake.calls) == 1


def test_inspection_reports_only_confirmed_missing_label_and_preserves_rows(tmp_path):
    project = Project.objects.create(name="Label inspection")
    client = admin_client()
    client.get(reverse("webapp:setup"))
    labels = ["F201", "F202", "F203", "F204", "F205"]
    fake = FakeClient(response(*groups(labels, "fuse")))
    image = png()
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.perception.AdvancedInspectionEngine",
                  side_effect=lambda settings: AdvancedInspectionEngine(settings, client=fake)):
        generated = generate(client, project, "Fuse assembly", image)
        draft = GenerationDraft.objects.get(pk=generated.json()["draft_id"])
        submitted = post_json(client, "submit", [draft.id], review_payload(draft.perception))
        assert submitted.status_code == 200, submitted.content
        ref = GoldenReference.objects.get(pk=submitted.json()["reference_id"])
        data = groups(labels, "fuse", missing="F202")
        data[2]["label"] = label(None, [450, 400, 500, 540], status="unreadable")
        data[3]["label"] = absent(area="partial", absence_evidence=False)
        fake.primary = response(*data)
        inspected = client.post(reverse("webapp:inspection_generate"), {
            "project_id": str(project.id), "panel_id": "P-1", "golden_reference_id": str(ref.id),
            "associate_name": "Inspector", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "generation_key": str(uuid4()), "image": SimpleUploadedFile("panel.png", image, content_type="image/png"),
        })
        assert inspected.status_code == 200, inspected.content
        inspection_draft = InspectionDraft.objects.get(pk=inspected.json()["draft_id"])
        assert json.loads(inspection_draft.perception["raw_provider_evidence"]["text"]) == fake.primary
        submitted = post_json(client, "inspection_submit", [inspection_draft.id], {"revision": 1, "confirmed": True})
        assert submitted.status_code == 200, submitted.content
        record = Inspection.objects.get(source_draft=inspection_draft)
        assert len(record.perception["devices"]) == 5
        assert record.perception["devices"][1]["upper"][0]["text"] == "-F202-1"
        report = ComparisonResult.objects.get(inspection=record).result
        assert report["schema_version"] == "panelsight.hierarchical_comparison.v4"
        assert report["summary"]["inspection_devices"] == 5
        assert report["status"] != "ERROR"
        assert any(f["code"] == "MISSING_DEVICE_LABEL" and f["inspection_device_obs_id"] == "D02"
                   for f in report["findings"])
        assert any(f["category"] == "incomplete" for f in report["findings"])
        page = client.get(reverse("webapp:inspection_review", args=[record.id]))
        assert page.status_code == 200 and b"Expected device label" in page.content
        assert len(fake.calls) == 2


def test_legacy_reference_uses_legacy_engine_for_new_inspection(tmp_path):
    project = Project.objects.create(name="Legacy reference")
    client = admin_client()
    client.get(reverse("webapp:inspect"))
    image = png()
    small = io.BytesIO()
    with Image.open(io.BytesIO(image)) as source:
        source.resize((400, 300)).save(small, format="PNG")
    from .test_inspections import perception_for
    def legacy(content, name, *, verify):
        assert verify is True
        data = perception_for(content)
        data["image"].update(original_width=900, original_height=600, sent_width=900, sent_height=600)
        return data, b"overlay"
    with override_settings(MEDIA_ROOT=tmp_path / "drafts", REFERENCE_ROOT=tmp_path / "references"), \
            patch("webapp.services.inspections.inspect_bytes", side_effect=legacy) as fake:
        reference = make_reference(project, tmp_path / "references", small.getvalue())
        generated = client.post(reverse("webapp:inspection_generate"), {
            "project_id": str(project.id), "panel_id": "P-2", "golden_reference_id": str(reference.id),
            "associate_name": "Inspector", "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
            "generation_key": str(uuid4()), "image": SimpleUploadedFile("panel.png", image, content_type="image/png"),
        })
        draft = InspectionDraft.objects.get(pk=generated.json()["draft_id"])
        assert draft.perception["device_id"]["text"]
        submitted = post_json(client, "inspection_submit", [draft.id], {"revision": 1, "confirmed": True})
        assert submitted.status_code == 200, submitted.content
        record = Inspection.objects.get(source_draft=draft)
        assert record.perception["device_id"]["text"]
        assert ComparisonResult.objects.get(inspection=record).schema_version == "panelsight.comparison.v3"
        assert client.get(reverse("webapp:inspection_review", args=[record.id])).status_code == 200
        assert fake.call_count == 1
