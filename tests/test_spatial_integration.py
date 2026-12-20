"""Phase 2 integration with committed Phase 1 contracts. Offline: no ABBY calls, no network."""
import json
import socket
import time
from pathlib import Path

import httpx
import numpy as np
import pytest

from inspection_engine import AdvancedInspectionEngine, AdvancedInspectionOptions, PerceptionV2, Settings
from spatial_engine import (
    SpatialInputError, analyze_spatial, generate_terminal_slot_model, load_spatial_evidence, localize_inspection,
    save_spatial_evidence, verify_spatial_source,
)
from spatial_engine.annotation import annotate_spatial
from spatial_engine.cli import main as cli_main
from spatial_engine.evaluation import SpatialTruth, evaluate_spatial
from spatial_engine.schemas import SpatialEvidence

from .conftest import FakeClient, make_synthetic_image
from .spatial_helpers import dev, perception
from .test_advanced_perception import device as raw_device, response as raw_response

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "spatial"


@pytest.fixture
def no_network(monkeypatch):
    original_connect = socket.socket.connect

    def refuse(*a, **k):
        raise AssertionError("Network access attempted")

    def connect_loopback_only(sock, address):
        # Windows asyncio uses a loopback socket pair for its internal wakeup pipe.
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1"):
            return original_connect(sock, address)
        return refuse()

    monkeypatch.setattr(socket.socket, "connect", connect_loopback_only)
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)


def test_committed_phase1_example_is_compatible(no_network):
    p = PerceptionV2.model_validate_json((ROOT / "Docs" / "advanced_perception_v2_example.json").read_text("utf-8"))
    ev = analyze_spatial(p)
    assert ev.source.inspection_id == p.inspection_id and verify_spatial_source(ev, p)
    assert {a.obs_id for a in ev.associations} == {o.obs_id for o in p.observations() if o.kind == "ferrule"}
    assert all(a.status.value == "provider_supported" for a in ev.associations)


@pytest.mark.parametrize("name", ["three_terminal_groups", "five_fuses", "multipole_mcb"])
def test_committed_spatial_fixtures(name, no_network):
    p = PerceptionV2.model_validate_json((FIX / f"perception_{name}.json").read_text("utf-8"))
    ev = analyze_spatial(p)
    assert ev.summary.accepted == ev.summary.ferrules > 0 and not ev.needs_review


def test_phase1_engine_output_flows_into_phase2_without_extra_requests(no_network):
    data = raw_response(raw_device("X1", 100), raw_device("X2", 400))
    client = FakeClient(primary=data)
    engine = AdvancedInspectionEngine(Settings(), client=client)
    result = engine.inspect_sync(make_synthetic_image(), AdvancedInspectionOptions(color_space="RGB"))
    assert len(client.calls) == 1
    ev = analyze_spatial(result.perception, image=result.original_rgb)
    model = generate_terminal_slot_model(result.perception, ev, reference_id="r", reference_version="1")
    localize_inspection(model, ev, {"REF-D01": "D01"})
    overlay = annotate_spatial(result.original_rgb, ev, model)
    assert len(client.calls) == 1, "Phase 2 must not issue ABBY requests"
    assert ev.additional_ai_requests == 0 and overlay.shape == result.original_rgb.shape
    assert ev.summary.ferrules == 4 and ev.summary.accepted == 4


def test_v1_and_v2_contracts_unchanged():
    from inspection_engine.schemas import SCHEMA_VERSION
    from inspection_engine.v2_schemas import SCHEMA_VERSION_V2
    assert SCHEMA_VERSION == "panelsight.perception.v1" and SCHEMA_VERSION_V2 == "panelsight.perception.v2"


def test_deterministic_outputs_and_serialization(tmp_path):
    p = PerceptionV2.model_validate_json((FIX / "perception_three_terminal_groups.json").read_text("utf-8"))
    a, b = analyze_spatial(p), analyze_spatial(json.loads(p.model_dump_json()))
    assert a.canonical_dict() == b.canonical_dict()
    path = save_spatial_evidence(a, tmp_path / "spatial.json")
    loaded = load_spatial_evidence(path)
    assert loaded == a and loaded.content_sha256() == a.content_sha256()
    assert SpatialEvidence.model_validate_json(a.model_dump_json()) == a


@pytest.mark.parametrize("bad", [{"schema_version": "panelsight.perception.v2"}, "not json", 42, {"devices": []}])
def test_malformed_evidence_is_rejected(bad):
    with pytest.raises(SpatialInputError):
        analyze_spatial(bad)


def test_contract_violation_after_mutation_is_rejected():
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [120, 230, 180, 290])]))
    p.devices[0].upper[0].parent_device_id = "D99"
    with pytest.raises(SpatialInputError):
        analyze_spatial(p)


def test_incomplete_evidence_is_handled_gracefully():
    p = perception()
    ev = analyze_spatial(p)
    assert ev.associations == [] and {i.code.value for i in ev.issues} >= {"NO_ELIGIBLE_DEVICES"}
    data = p.model_dump(mode="json")
    data["status"] = "ERROR"
    ev2 = analyze_spatial(data)
    assert "PERCEPTION_ERROR" in {i.code.value for i in ev2.issues} and ev2.needs_review
    m = generate_terminal_slot_model(data, ev2, reference_id="r", reference_version="1")
    assert m.quality.status == "invalid"


def test_corrupted_spatial_evidence_is_rejected(tmp_path):
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [120, 230, 180, 290])]))
    data = analyze_spatial(p).model_dump(mode="json")
    data["associations"][0]["needs_review"] = True
    with pytest.raises(SpatialInputError):
        load_spatial_evidence(data)
    data = analyze_spatial(p).model_dump(mode="json")
    data["associations"][0]["selected_parent_device_id"] = "D02"
    with pytest.raises(SpatialInputError):
        load_spatial_evidence(data)


def test_bounded_complexity_for_dense_crops():
    devices = []
    for i in range(120):
        x0 = 20 + i * 40
        devices.append(dev([x0, 300, x0 + 40, 600], f"T{i}", upper=[(f"u{i}{k}", [x0 + 2 + k * 9, 230 - (k % 2) * 40,
                                                                                   x0 + 9 + k * 9, 290 - (k % 2) * 40])
                                                                    for k in range(4)],
                           lower=[(f"l{i}{k}", [x0 + 2 + k * 9, 610, x0 + 9 + k * 9, 670]) for k in range(4)]))
    p = perception(*devices, width=5000, height=1000)
    start = time.perf_counter()
    ev = analyze_spatial(p)
    elapsed = time.perf_counter() - start
    assert ev.summary.ferrules == 960
    # Each ferrule is evaluated only against horizontally plausible devices (<= 3 here), two rows each.
    assert ev.metrics.candidate_pairs_evaluated <= 960 * 2 * 3
    assert elapsed < 20


def test_annotation_does_not_modify_source_image():
    from spatial_engine.images import rgb_sha256
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [120, 230, 180, 290]), ("b", [170, 230, 230, 290])]),
                   dev([200, 300, 300, 600], "X2", rows={"upper": "present", "lower": "present"}),
                   unassigned=[{"text": "z", "box": [800, 50, 860, 110], "status": "ok", "candidates": []}])
    img = np.full((1000, 1000, 3), 200, np.uint8)
    p.image.sha256 = rgb_sha256(img)
    ev = analyze_spatial(p)
    m = generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1")
    before = img.copy()
    out = annotate_spatial(img, ev, m)
    assert np.array_equal(img, before) and out.shape == img.shape and not np.array_equal(out, img[..., ::-1])
    with pytest.raises(ValueError):
        annotate_spatial(np.zeros((10, 10, 3), np.uint8), ev)


def test_evaluation_against_verified_truth():
    p = PerceptionV2.model_validate_json((FIX / "perception_three_terminal_groups.json").read_text("utf-8"))
    truth = SpatialTruth.model_validate(json.loads((FIX / "truth_three_terminal_groups.json").read_text("utf-8")))
    ev = analyze_spatial(p)
    admin = json.loads((FIX / "admin_three_terminal_groups.json").read_text("utf-8"))
    model = generate_terminal_slot_model(p, ev, reference_id="r", reference_version="1", admin_definitions=admin)
    loc = localize_inspection(model, ev, {"REF-D01": "D01", "REF-D02": "D02", "REF-D03": "D03"})
    m = evaluate_spatial([(truth, ev)], localizations={truth.image: loc})
    assert m["parent_accuracy_accepted"] == 1.0 and m["incorrect_acceptance_rate"] == 0.0
    assert m["row_accuracy_accepted"] == 1.0 and m["coverage"] == 1.0 and m["ambiguity_rate"] == 0.0
    assert m["localization_error_mean"] == 0.0 and m["false_certainty_rate"] is None
    # Only D03 upper has verified slots (6 of 20 ferrules): accuracy over all known slot truths.
    assert m["counts"]["slot_confirmed"] == 6 and m["slot_confirmation_precision"] == 1.0
    swapped = truth.model_copy(deep=True)
    swapped.ferrules[0].parent = "X2"
    assert evaluate_spatial([(swapped, ev)])["incorrect_acceptance_rate"] > 0
    with pytest.raises(ValueError):
        SpatialTruth.model_validate({**json.loads(truth.model_dump_json()), "verified": False})


def test_cli_analyze_slots_evaluate(tmp_path, capsys):
    src = FIX / "perception_three_terminal_groups.json"
    out = tmp_path / "spatial.json"
    assert cli_main(["analyze", str(src), "--out", str(out)]) == 0
    assert cli_main(["slots", str(src), str(out), "--reference-id", "r", "--reference-version", "1",
                     "--admin", str(FIX / "admin_three_terminal_groups.json"), "--out", str(tmp_path / "s.json")]) == 0
    assert cli_main(["evaluate", str(FIX / "truth_three_terminal_groups.json"), str(out)]) == 0
    printed = capsys.readouterr().out
    assert '"parent_accuracy_accepted": 1.0' in printed
    assert cli_main(["analyze", str(tmp_path / "missing.json"), "--out", str(out)]) == 2
