"""Offline validation and protected preview regression tests."""
import hashlib
import json
import tomllib
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from PIL import Image, ImageOps

from adaptive_verification.completeness import plan_review_regions
from adaptive_verification import AdaptiveConfig, AdaptiveInspectionEngine
from adaptive_verification.validation import diagnose, run_validation
from adaptive_verification.validation_cli import main as validate_cli
from inspection_engine import Settings
from inspection_engine.prompts import HIERARCHICAL_PROMPT_VERSION
from inspection_engine.v2_schemas import PerceptionV2
from webapp.models import GoldenReference, Inspection, InspectionDraft, Project, ProjectAccess

from .conftest import make_response, make_synthetic_image
from .test_advanced_perception import device, response


class OfflineClient:
    def __init__(self, data):
        self.data, self.calls = data, []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["text"].startswith("Verify these targets"):
            entries = json.loads(kwargs["text"].split("\n", 1)[1])
            return make_response(json.dumps({"findings": [
                {"obs_id": e["obs_id"], "roi_id": e["roi_id"], "box": e["target_box"],
                 "text": None, "ocr_status": "unreadable", "visibility": "inconclusive"} for e in entries]}))
        return make_response(json.dumps(self.data))


def png():
    ok, data = cv2.imencode(".png", cv2.cvtColor(make_synthetic_image(), cv2.COLOR_RGB2BGR))
    assert ok
    return data.tobytes()


def test_full_pipeline_preserves_hierarchy_overlay_and_one_call():
    client = OfflineClient(response(device("F201", 20, type="fuse"), device("F202", 300, type="fuse"),
                                    device("F203", 580, type="fuse")))
    run = run_validation(png(), profile="fuse", name="crop.png", settings=Settings(), client=client)
    p = run.inspection.primary.perception
    assert p.schema_version == "panelsight.perception.v2"
    assert [d.device_id.text for d in p.devices] == ["F201", "F202", "F203"]
    assert run.annotation_png and len(client.calls) == 1
    assert run.inspection.spatial is not None and run.inspection.verification is not None
    assert run.findings["stages"]["primary_inference"]["raw_devices"] == 3
    assert run.findings["stages"]["primary_inference"]["devices_array_present"] is True
    assert run.findings["stages"]["schema_validation"]["eligible_devices"] == 3
    assert run.findings["execution"]["prompt_version"] == HIERARCHICAL_PROMPT_VERSION
    assert run.findings["execution"]["primary_engine"] == "AdvancedInspectionEngine"
    assert run.findings["stages"]["annotation"]["device_boxes"] == 3
    assert run.findings["accuracy"] is None
    assert PerceptionV2.model_validate(run.structured()["perception"]) == p


@pytest.mark.parametrize("profile,labels,kind", [
    ("terminal_block", ["X1", "X2", "X9"], "terminal_block"),
    ("fuse", ["F201", "F202", "F203", "F204", "F205"], "fuse"),
    ("mcb", ["FCM10"], "mcb"),
])
def test_preview_pipeline_keeps_logical_devices_separate(profile, labels, kind):
    step = 950 // len(labels)
    devices = []
    for i, label in enumerate(labels):
        x = 10 + i * step
        d = device(label, x, type=kind)
        d["box"] = [300, x, 700, x + step - 10]
        d["label"]["box"] = [450, x + 5, 500, x + step - 15]
        d["upper"][0]["box"] = [100, x + 5, 200, x + step - 15]
        d["lower"][0]["box"] = [800, x + 5, 900, x + step - 15]
        devices.append(d)
    run = run_validation(png(), profile=profile, settings=Settings(), client=OfflineClient(response(*devices)))
    p = run.inspection.primary.perception
    assert [d.device_id.text for d in p.devices] == labels
    assert all(len(d.upper) == len(d.lower) == 1 for d in p.devices)
    assert run.findings["stages"]["annotation"]["device_boxes"] == len(labels)


def test_adaptive_budget_keeps_primary_and_verification_bounded():
    d = device("X1", boundary="ambiguous")
    client = OfflineClient(response(d))
    engine = AdaptiveInspectionEngine(Settings(), config=AdaptiveConfig(enabled=True, max_calls=0), client=client)
    result = engine.inspect_sync(png())
    assert len(client.calls) == 1 and not result.verification.calls
    assert result.verification.needs_review
    client = OfflineClient(response(d))
    engine = AdaptiveInspectionEngine(Settings(), config=AdaptiveConfig(
        enabled=True, max_calls=1, max_http_attempts=1), client=client)
    result = engine.inspect_sync(png())
    assert len(client.calls) <= 2
    assert sum(c.attempts for c in result.verification.calls) <= 1


def test_visibility_and_unassigned_remain_traceable():
    partial = device("X2", 400, fraction=.3, visibility="partial")
    partial["label"] = {"text": None, "box": None, "status": "unavailable", "candidates": [],
                        "visibility": "absent", "area": "visible", "absence_evidence": True}
    client = OfflineClient(response(device("X1", 50), partial, unassigned=[
        {"kind": "ferrule", "row": "upper", "text": None, "box": [50, 800, 100, 850],
         "status": "unreadable", "candidates": []}]))
    run = run_validation(png(), settings=Settings(), client=client)
    p = run.inspection.primary.perception
    assert len(p.devices) == 1 and len(p.partial_devices) == 1 and len(p.unassigned) == 1
    stages = run.findings["devices"]
    assert sum(d["visibility_filtered"] for d in stages) == 1
    assert run.findings["stages"]["primary_inference"]["raw_ferrules"] == 5
    assert p.unassigned[0].needs_review
    assert len(client.calls) <= 3


def test_parse_failure_reports_raw_without_inventing_detection():
    class BadClient:
        async def complete(self, **kwargs):
            return make_response('{"devices":', truncated=True)
    run = run_validation(png(), settings=Settings(), client=BadClient())
    assert run.findings["stages"]["primary_inference"]["truncated"]
    assert run.findings["stages"]["primary_inference"]["raw_devices"] is None
    assert not run.findings["stages"]["parsing"]["parsed"]
    assert run.inspection.spatial is None


def test_review_regions_require_structure_and_support_and_exclude_known():
    client = OfflineClient(response(device("X1", 50)))
    p = run_validation(png(), settings=Settings(), client=client).inspection.primary.perception
    image = np.full((600, 900, 3), 230, np.uint8)
    assert plan_review_regions(image, p) == []
    for x in (270, 460, 650):
        cv2.rectangle(image, (x, 190), (x + 130, 440), (25, 25, 25), 4)
        cv2.rectangle(image, (x + 35, 260), (x + 95, 360), (210, 230, 35), -1)
    regions = plan_review_regions(image, p, max_regions=2)
    assert 0 < len(regions) <= 2
    assert all(r["review_only"] and "label_color_region" in r["evidence"] for r in regions)
    assert not plan_review_regions(image, p, max_regions=0)


def test_verified_truth_metrics_and_stage_matching():
    from inspection_engine.v2_evaluation import VerifiedTruth
    run = run_validation(png(), name="crop.png", settings=Settings(),
                         client=OfflineClient(response(device("X1", 100))))
    p = run.inspection.primary.perception
    d = p.devices[0]
    truth = VerifiedTruth.model_validate({"image": "crop.png", "verified": True,
        "devices": [{"key": "X1", "box": d.device.box_px, "label": {"text": "X1"}}],
        "ferrules": []})
    findings = diagnose(p, run.inspection.spatial, run.inspection.verification, annotation_ok=True, truth=truth)
    assert findings["accuracy"]["device_recall"] == 1
    assert findings["verified_truth_stages"][0]["raw_box_match"] == "devices[0]"
    assert findings["verified_truth_stages"][0]["canonical_match"] == d.obs_id


def test_cli_requires_authorization_and_writes_complete_evidence(tmp_path):
    source = tmp_path / "crop.png"
    source.write_bytes(png())
    dest = tmp_path / "run"
    args = ["inspect", "--image", str(source), "--output", str(dest)]
    assert validate_cli(args) == 2 and not dest.exists()
    real_run = run_validation
    with patch("adaptive_verification.validation_cli.run_validation", side_effect=lambda image, **kw:
               real_run(image, **kw, client=OfflineClient(response(device())))):
        assert validate_cli([*args, "--allow-live"]) == 0
    assert (dest / "source.png").read_bytes() == source.read_bytes()
    with Image.open(dest / "original.png") as original, Image.open(source) as expected:
        assert original.convert("RGB").tobytes() == expected.convert("RGB").tobytes()
    assert {"perception.json", "spatial.json", "verification.json", "annotated.png",
            "primary_response.redacted.txt", "findings.json", "summary_table.json", "summary_table.md",
            "exclusions.json", "metrics.json", "parsed_response.json"} <= {p.name for p in dest.iterdir()}
    assert validate_cli(["diagnose", "--run", str(dest)]) == 0
    assert validate_cli([*args, "--allow-live"]) == 2
    (dest / "source.png").write_bytes(b"changed")
    assert validate_cli(["diagnose", "--run", str(dest)]) == 2


@pytest.mark.django_db
@override_settings(PANELSIGHT_ADVANCED_PREVIEW=True, PANELSIGHT_REQUIRE_AUTH=False)
def test_preview_authorization_and_no_production_records():
    user = get_user_model().objects.create_user(username="preview-admin", password="test-password")
    project = Project.objects.create(name="Preview project")
    client = Client()
    url = "/validation/advanced/"
    assert client.get(url).status_code == 403
    client.force_login(user)
    assert client.get(url).status_code == 403
    ProjectAccess.objects.create(user=user, project=project, role=ProjectAccess.Role.ADMINISTRATOR)
    assert client.get(url).status_code == 200
    with override_settings(PANELSIGHT_ADVANCED_PREVIEW=False):
        assert client.get(url).status_code == 404
    before = [m.objects.count() for m in (GoldenReference, Inspection, InspectionDraft)]
    def upload():
        return SimpleUploadedFile("source.png", png(), content_type="image/png")
    fields = {"image": upload(), "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "profile": "fuse"}
    with patch("webapp.advanced_views.run_validation") as mocked:
        assert client.post(url, fields).status_code == 200
        mocked.assert_not_called()
    fields.update(image=upload(), authorize_live="yes")
    with patch("webapp.advanced_views.run_validation", side_effect=lambda image, **kw:
               run_validation(image, **kw, client=OfflineClient(response(device("F201", 50, type="fuse"))))):
        res = client.post(url, fields)
    assert res.status_code == 200
    assert b"F201" in res.content and b"panelsight.perception.v2" in res.content
    assert "no-store" in res.headers["Cache-Control"]
    assert before == [m.objects.count() for m in (GoldenReference, Inspection, InspectionDraft)]


@pytest.mark.django_db
@override_settings(PANELSIGHT_ADVANCED_PREVIEW=True, PANELSIGHT_REQUIRE_AUTH=False)
def test_preview_requires_csrf_even_for_administrator():
    user = get_user_model().objects.create_superuser("preview-root", password="test-password")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    assert client.post("/validation/advanced/", {"authorize_live": "yes"}).status_code == 403


@pytest.mark.django_db
@override_settings(PANELSIGHT_ADVANCED_PREVIEW=True, PANELSIGHT_REQUIRE_AUTH=False)
def test_inspection_page_links_to_multi_device_preview_without_legacy_fallback():
    user = get_user_model().objects.create_superuser("routing-admin", password="test-password")
    client = Client()
    client.force_login(user)
    page = client.get("/inspect/")
    assert page.status_code == 200 and b"/validation/advanced/" in page.content
    fields = {"image": SimpleUploadedFile("source.png", png(), content_type="image/png"),
              "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "profile": "fuse", "authorize_live": "yes"}
    data = response(device("F201", 20, type="fuse"), device("F202", 320, type="fuse"),
                    device("F203", 620, type="fuse"))
    with patch("inspection_engine.engine.InspectionEngine._inspect", side_effect=AssertionError("legacy")), \
         patch("webapp.advanced_views.run_validation", side_effect=lambda image, **kw:
               run_validation(image, **kw, client=OfflineClient(data))):
        result = client.post("/validation/advanced/", fields)
    assert result.status_code == 200
    assert all(label in result.content for label in (b"F201", b"F202", b"F203"))
    assert b"AdaptiveInspectionEngine" in result.content and b"panelsight.perception.v2" in result.content
    assert HIERARCHICAL_PROMPT_VERSION.encode() in result.content
    assert len(result.context["devices"]) == 3


@pytest.mark.django_db
@override_settings(PANELSIGHT_ADVANCED_PREVIEW=True, PANELSIGHT_REQUIRE_AUTH=False)
def test_invalid_exclusions_do_not_send_a_live_request():
    user = get_user_model().objects.create_superuser("exclusion-admin", password="test-password")
    client = Client()
    client.force_login(user)
    fields = {"image": SimpleUploadedFile("source.png", png(), content_type="image/png"),
              "crop": json.dumps({"x": 0, "y": 0, "width": 900, "height": 600}),
              "profile": "fuse", "authorize_live": "yes",
              "exclusions": '{"ignore_regions":[{"name":"rail","box_px":[0,0,901,10],"reason":"rail"}]}' }
    with patch("webapp.advanced_views.run_validation") as mocked:
        assert client.post("/validation/advanced/", fields).status_code == 200
        mocked.assert_not_called()


def test_cleanup_preserves_packaging_and_legacy_adapter():
    from inspection_engine import InspectionEngine
    from webapp.services import perception

    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["scripts"]["panelsight-validate"] == "adaptive_verification.validation_cli:main"
    assert "adaptive_verification" in config["tool"]["setuptools"]["packages"]
    assert perception.InspectionEngine is InspectionEngine
    for template in ("image_preparation_inspect.html", "advanced_preview.html"):
        text = (root / "webapp" / "templates" / "webapp" / template).read_text(encoding="utf-8")
        assert "_crop_controls.html" in text and "_camera_dialog.html" in text


@pytest.mark.parametrize("source,box,digest", [
    ("n-tbF2.jpg", (145, 1300, 1950, 2730), "626cc5fad0ad2842579faa900470e15947fef665721dd8fd95d56ce24b151d81"),
    ("mcbF11.jpg", (740, 770, 1365, 2850), "d2f68979f4ab3e7ac0788462dfa0630394c92db07293f3332ae30f2cdaa21ea6"),
    ("fuseF11.jpg", (170, 520, 1960, 3020), "0b94671986b2488e00a3c8448abdf91cb5a588be0e94cc113b43332198aa9d6c"),
])
def test_authorized_original_crop_pixel_integrity(source, box, digest):
    path = Path(__file__).resolve().parents[1] / "assets" / source
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    with Image.open(path) as image:
        crop = ImageOps.exif_transpose(image).convert("RGB").crop(box)
    assert crop.size == (box[2] - box[0], box[3] - box[1])
