"""Offline evaluation and CLI tests using manually specified synthetic truth."""
import json

import pytest
from pydantic import ValidationError

from inspection_engine.v2_cli import main
from inspection_engine import AdvancedInspectionEngine, Settings
from .conftest import FakeClient
from inspection_engine.v2_evaluation import VerifiedTruth, evaluate_v2, load_truth_pairs, operational_metrics
from .test_advanced_perception import device, ferrule, response, run


def truth_for(pred):
    d = pred.devices[0]
    return {
        "image": pred.image.name, "verified": True,
        "devices": [{"key": "A", "box": d.device.box_px, "label": {"text": "X1"}}],
        "ferrules": [
            {"box": d.upper[0].box_px, "text": "-X1-1", "parent": "A", "row": "upper"},
            {"box": d.lower[0].box_px, "text": "-X1-2", "parent": "A", "row": "lower"},
        ],
    }


def test_verified_metrics_and_wrong_association():
    r, _ = run(response(device()))
    p = r.perception
    raw = truth_for(p)
    truth = VerifiedTruth.model_validate(raw)
    scores = evaluate_v2([(truth, p)])
    assert all(scores[k] == 1 for k in (
        "device_precision", "device_recall", "device_count_accuracy", "mean_matched_device_iou",
        "device_label_exact_match", "ferrule_precision", "ferrule_recall", "ferrule_ocr_exact_match",
        "preliminary_association_accuracy", "row_assignment_accuracy"))
    raw["ferrules"][0]["row"] = "lower"
    raw["ferrules"][0]["text"] = "wrong"
    raw["devices"][0]["box"] = [0, 0, 20, 20]
    scores = evaluate_v2([(VerifiedTruth.model_validate(raw), p)])
    assert scores["device_recall"] == 0 and scores["preliminary_association_accuracy"] == 0
    assert scores["row_assignment_accuracy"] == .5 and scores["ferrule_ocr_exact_match"] == .5
    op = operational_metrics([p])
    assert op["average_api_requests_per_image"] == 1 and op["input_tokens"] == 1000
    assert op["average_primary_latency_s"] == .01


def test_unverified_and_bad_ground_truth_rejected():
    p = run(response(device()))[0].perception
    raw = truth_for(p)
    raw["verified"] = False
    with pytest.raises(ValidationError):
        VerifiedTruth.model_validate(raw)
    raw["verified"] = True
    raw["ferrules"][0]["parent"] = "missing"
    with pytest.raises(ValidationError):
        VerifiedTruth.model_validate(raw)
    with pytest.raises(ValueError):
        evaluate_v2([], 0)


def test_cli_offline_evaluation_and_live_gate(tmp_path, capsys, monkeypatch):
    p = run(response(device()))[0].perception
    prediction = tmp_path / "metadata.json"
    prediction.write_text(p.model_dump_json(), encoding="utf-8")
    truth = tmp_path / "truth.json"
    truth.write_text(json.dumps(truth_for(p)), encoding="utf-8")
    assert main(["evaluate", "--predictions", str(prediction)]) == 0
    assert json.loads(capsys.readouterr().out)["accuracy"] is None
    assert main(["evaluate", "--predictions", str(prediction), "--ground-truth", str(truth)]) == 0
    assert json.loads(capsys.readouterr().out)["accuracy"]["device_count_accuracy"] == 1
    monkeypatch.setattr("inspection_engine.v2_cli.load_settings", lambda *a: pytest.fail("live gate bypassed"))
    assert main(["inspect", "--image", "anything.jpg"]) == 2
    assert "requires --allow-live" in capsys.readouterr().err
    assert main(["batch", "--input", "anything"]) == 2


def test_unmatched_truth_is_reported(tmp_path):
    p = run(response(device()))[0].perception
    raw = truth_for(p)
    raw["image"] = "other.png"
    path = tmp_path / "truth.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    pairs, missing = load_truth_pairs(path, [p])
    assert pairs == [] and missing == ["other.png"]


def test_crop_and_offline_annotation(tmp_path, synthetic_png):
    original = synthetic_png.read_bytes()
    crop = tmp_path / "crop.png"
    assert main(["crop", "--image", str(synthetic_png), "--box", "100", "100", "800", "550",
                 "--output", str(crop)]) == 0
    assert synthetic_png.read_bytes() == original
    assert main(["crop", "--image", str(synthetic_png), "--box", "100", "100", "800", "550",
                 "--output", str(crop)]) == 1
    p = AdvancedInspectionEngine(Settings(), client=FakeClient(primary=response(device()))).inspect_sync(crop).perception
    metadata = tmp_path / "metadata.json"
    metadata.write_text(p.model_dump_json(), encoding="utf-8")
    overlay = tmp_path / "overlay.jpg"
    assert main(["annotate", "--image", str(crop), "--metadata", str(metadata), "--output", str(overlay)]) == 0
    assert overlay.is_file()
    assert main(["annotate", "--image", str(synthetic_png), "--metadata", str(metadata),
                 "--output", str(tmp_path / "wrong.jpg")]) == 1


def test_cli_inspect_uses_one_mocked_request(tmp_path, synthetic_png, monkeypatch):
    client = FakeClient(primary=response(device()))
    settings = Settings(api_key="offline-test-key")
    monkeypatch.setattr("inspection_engine.v2_cli.load_settings", lambda *args: settings)
    monkeypatch.setattr("inspection_engine.v2_cli.AdvancedInspectionEngine",
                        lambda s: AdvancedInspectionEngine(s, client=client))
    assert main(["inspect", "--image", str(synthetic_png), "--output", str(tmp_path), "--allow-live"]) == 0
    assert len(client.calls) == 1
    metadata = list(tmp_path.rglob("metadata.json"))
    assert len(metadata) == 1
    assert json.loads(metadata[0].read_text(encoding="utf-8"))["schema_version"] == "panelsight.perception.v2"
