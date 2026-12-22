"""Phase 3 contract and integration tests. All inference is scripted offline."""
import asyncio
import json
import time

import numpy as np
import pytest

from adaptive_verification import (
    AdaptiveConfig, AdaptiveInspectionEngine, Finding, VerificationTruth, build_plan, diagnostics,
    evaluate, execute_plan, load_evidence, load_plan, reconcile, save_evidence, verify_existing,
)
from adaptive_verification.cli import main as cli_main
from adaptive_verification.roi import map_box, render_roi, source_box_for
from adaptive_verification.schemas import Findings
from inspection_engine import AdvancedInspectionOptions, Settings
from inspection_engine.exceptions import AbbyNetworkError
from spatial_engine import analyze_spatial, generate_terminal_slot_model
from spatial_engine.exceptions import ReferenceMismatchError
from spatial_engine.images import rgb_sha256
from spatial_engine.io import write_json_new

from .conftest import make_response
from .spatial_helpers import dev, perception
from .test_advanced_perception import device as raw_device, response as raw_response


@pytest.fixture
def scene():
    rgb = np.random.default_rng(13).integers(25, 230, (800, 800, 3), dtype=np.uint8)
    p = perception(
        dev([100, 300, 260, 600], "X1", upper=[("a", [120, 230, 180, 290])]),
        dev([300, 300, 460, 600], "X2", "mcb", lower=[("b", [330, 610, 390, 680])]),
        width=800, height=800,
    )
    p.image.sha256 = rgb_sha256(rgb)
    return p, rgb


def uncertain(p, index=0):
    p.devices[index].device_id.status = "unreadable"
    p.devices[index].device_id.text = None


class ScriptedClient:
    def __init__(self, primary=None, overrides=None, failure=None, raw=None):
        self.primary, self.overrides, self.failure, self.raw = primary, overrides or {}, failure, raw
        self.calls = []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        if not kwargs["text"].startswith("Verify these targets"):
            return make_response(json.dumps(self.primary))
        if self.failure:
            raise self.failure
        if self.raw is not None:
            return make_response(self.raw)
        entries = json.loads(kwargs["text"].split("\n", 1)[1])
        findings = []
        for entry in entries:
            f = {"obs_id": entry["obs_id"], "roi_id": entry["roi_id"], "box": entry["target_box"],
                 "text": "X1", "ocr_status": "ok", "visibility": "readable"}
            f.update(self.overrides.get(entry["obs_id"], {}))
            findings.append(f)
        return make_response(json.dumps({"findings": findings}), attempts=2, retries=1)


def run(coro):
    return asyncio.run(coro)


def plan_for(p, rgb, **kwargs):
    s = analyze_spatial(p)
    return s, build_plan(p, s, rgb, AdaptiveConfig(enabled=True, **kwargs))


def finding_for(plan, target, **kwargs):
    roi = next(r for r in plan.rois if r.roi_id == target.roi_id)
    box = map_box(target.anchor_px, roi.source_to_roi, roi.width, roi.height) if target.anchor_px else None
    return Finding(obs_id=target.obs_id, roi_id=roi.roi_id, box=box, **kwargs)


def test_clean_and_disabled_require_no_extra_calls(scene):
    p, rgb = scene
    s = analyze_spatial(p)
    cfg = AdaptiveConfig(enabled=True)
    client = ScriptedClient()
    evidence = run(verify_existing(p, s, rgb, cfg, client=client))
    assert not evidence.plan.targets and not evidence.calls and not evidence.needs_review
    uncertain(p)
    s = analyze_spatial(p)
    evidence = run(verify_existing(p, s, rgb, client=client))
    assert not client.calls and evidence.plan.targets[0].skip_reason == "disabled"
    assert evidence.needs_review


def test_application_recovers_unresolved_ocr_without_repeating_primary(scene, monkeypatch):
    from webapp.services import perception as service
    from adaptive_verification.schemas import VerificationEvidence
    p, rgb = scene
    client = ScriptedClient()

    async def opened():
        return client

    async def closed():
        pass

    client.open, client.aclose = opened, closed
    monkeypatch.setattr("inspection_engine.abby_client.AbbyClient", lambda settings: client)
    monkeypatch.setattr(service, "_settings", lambda: Settings(api_key="k" * 12))
    assert service.verify_bound_hierarchical(rgb, p.model_dump(mode="json"), {}) is None
    assert not client.calls
    uncertain(p)
    before = p.model_dump_json()
    raw = service.verify_bound_hierarchical(rgb, p.model_dump(mode="json"), {})
    evidence = VerificationEvidence.model_validate(raw)
    evidence.require_integrity()
    assert len(client.calls) == 1
    assert client.calls[0]["text"].startswith("Verify these targets")
    assert evidence.decisions[0].outcome == "resolved"
    assert p.model_dump_json() == before


def test_application_targets_only_geometrically_matched_confusable_readings():
    from hierarchical_comparison.synthetic import build_case
    from inspection_engine.v2_schemas import PerceptionV2
    from spatial_engine import load_spatial_config
    from tests.hierarchical_comparison.helpers import two_groups
    from webapp.services.perception import _confusable_ocr_targets

    reference = two_groups(up1=("-XO-1", "-XO-2"), labels=("XO", "X2"))
    observed = two_groups(up1=("-X0-1", "-XO-2"), labels=("X0", "X2"))
    case = build_case(reference, observed, tag="target-confusable")
    metadata = {**case.reference_meta, "phase4": {
        "spatial": case.reference_spatial.model_dump(mode="json"),
        "slot_model": case.slot_model.model_dump(mode="json"),
        "spatial_config": load_spatial_config().model_dump(mode="json"),
    }}
    primary = PerceptionV2.model_validate(case.inspection_meta["original_perception"])
    assert _confusable_ocr_targets(primary, case.inspection_spatial, metadata) == {
        "D01-ID": ("device_label",), "D01-U01": ("ferrule_ocr",),
    }
    clean = build_case(reference, reference, tag="target-clean")
    primary = PerceptionV2.model_validate(clean.inspection_meta["original_perception"])
    assert _confusable_ocr_targets(primary, clean.inspection_spatial, metadata) == {}


def test_batched_targeted_ocr_preserves_primary_and_spatial(scene):
    p, rgb = scene
    uncertain(p, 0)
    uncertain(p, 1)
    s, plan = plan_for(p, rgb)
    before = p.model_dump_json(), s.model_dump_json()
    client = ScriptedClient(overrides={"D02-ID": {"text": "X2"}})
    evidence = run(execute_plan(plan, p, s, rgb, client))
    evidence.require_integrity()
    assert len(client.calls) == len(plan.batches) == 1
    assert len(client.calls[0]["images"]) == 2
    assert all(i.mime_type == "image/png" for i in client.calls[0]["images"])
    assert all(d.outcome == "resolved" and not d.review_required for d in evidence.decisions)
    assert (p.model_dump_json(), s.model_dump_json()) == before
    diag = diagnostics(evidence)
    assert diag["started_completions"] == 1 and diag["http_attempts"] == 2 and diag["retries"] == 1
    assert diag["token_usage"]["input_tokens"] == {"reported_sum": 1000, "reported_calls": 1}
    assert "X1" not in client.calls[0]["text"] and "X2" not in client.calls[0]["text"]


def test_group_overlapping_regions_and_bound_budgets(scene):
    p, rgb = scene
    uncertain(p, 0)
    uncertain(p, 1)
    # Nearby labels can share a crop while retaining separate target coordinates.
    s, grouped = plan_for(p, rgb, group_gap_px=200, max_group_area_ratio=4)
    assert len(grouped.rois) == 1 and len(grouped.rois[0].target_ids) == 2
    grouped.require_integrity()
    for options, count, reason in [
        ({"max_targets": 1}, 1, "target_budget"),
        ({"max_calls": 0}, 0, "request_or_token_budget"),
        ({"max_http_attempts": 0}, 0, "request_or_token_budget"),
        ({"max_total_output_tokens": 0}, 0, "request_or_token_budget"),
    ]:
        plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True, **options))
        plan.require_integrity()
        assert sum(t.decision == "verify" for t in plan.targets) == count
        assert reason in {t.skip_reason for t in plan.targets}
    limited = build_plan(p, s, rgb, AdaptiveConfig(enabled=True, group_gap_px=200,
        max_group_area_ratio=4, max_total_output_tokens=280))
    limited.require_integrity()
    assert sum(t.decision == "verify" for t in limited.targets) == 1
    assert limited.batches[0].max_output_tokens == 280


@pytest.mark.parametrize("angle", [0, 90, -90, 180, 27])
def test_roi_transform_and_original_resolution(scene, angle):
    _, rgb = scene
    cfg = AdaptiveConfig(enabled=True, min_blur_score=0)
    roi, png = render_roi(rgb, (20, 30, 220, 150), angle, cfg, "R001", ("A",))
    assert png.startswith(b"\x89PNG")
    box = (60, 60, 100, 90)
    projected = map_box(box, roi.source_to_roi, roi.width, roi.height)
    recovered = source_box_for(roi, projected, 800, 800)
    if angle % 90 == 0:
        assert recovered == box
    else:
        assert recovered[0] <= box[0] and recovered[2] >= box[2]
    assert source_box_for(roi, (-1, 0, 2, 2), 800, 800) is None


def test_resize_limits_and_clipping(scene):
    p, rgb = scene
    uncertain(p)
    s = analyze_spatial(p)
    cfg = AdaptiveConfig(enabled=True, max_side_px=32, max_roi_pixels=600, min_side_px=4, upscale=2)
    plan = build_plan(p, s, rgb, cfg)
    plan.require_integrity()
    assert all(max(r.width, r.height) <= 32 and r.width * r.height <= 600 for r in plan.rois)
    roi, _ = render_roi(rgb, (0, 0, 100, 100), 0, AdaptiveConfig(enabled=True, upscale=2), "R", ("A",))
    assert (roi.width, roi.height) == (200, 200) and roi.scale == (2, 2)


def test_image_quality_integrity_and_payload_skips(scene):
    p, rgb = scene
    uncertain(p)
    s = analyze_spatial(p)
    with pytest.raises(ReferenceMismatchError):
        build_plan(p, s, rgb[:, ::-1].copy(), AdaptiveConfig(enabled=True))
    black = np.zeros_like(rgb)
    p.image.sha256 = rgb_sha256(black)
    s = analyze_spatial(p)
    plan = build_plan(p, s, black, AdaptiveConfig(enabled=True))
    assert plan.targets[0].skip_reason == "insufficient_image_quality" and not plan.batches
    p.image.sha256 = rgb_sha256(rgb)
    s = analyze_spatial(p)
    plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True, max_png_bytes=256))
    assert not plan.batches and plan.targets[0].skip_reason == "png_payload_limit"
    plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True, max_source_pixels=256))
    assert plan.targets[0].skip_reason == "source_region_too_large"


def test_duplicate_identity_alone_does_not_request_verification(scene):
    p, rgb = scene
    p.devices[1].device_id.text = "X1"
    s, plan = plan_for(p, rgb)
    assert not plan.targets and not plan.batches
    uncertain(p)
    p.devices[0].device_id.candidates = ["X1"]
    s, plan = plan_for(p, rgb)
    target = plan.targets[0]
    finding = finding_for(plan, target, text="Z9", ocr_status="ok", visibility="readable")
    assert reconcile(plan, p, s, {target.obs_id: finding})[0].outcome == "conflict"


def test_label_absence_requires_visible_area_and_evidence(scene):
    p, rgb = scene
    uncertain(p)
    p.devices[0].device_id.label_visibility = "uncertain"
    s, plan = plan_for(p, rgb)
    t = plan.targets[0]
    base = dict(obs_id=t.obs_id, roi_id=t.roi_id, visibility="empty", absence_evidence=True)
    f = Finding(**base, expected_area="partial")
    assert reconcile(plan, p, s, {t.obs_id: f})[0].outcome == "unresolved"
    f = Finding(**base, expected_area="visible")
    assert reconcile(plan, p, s, {t.obs_id: f})[0].outcome == "resolved"
    p.devices[0].device_id.label_visibility = "present"
    with pytest.raises(ValueError):
        reconcile(plan, p, s, {t.obs_id: f})


def test_unassigned_missing_geometry_never_fabricates_region(scene):
    p, rgb = scene
    data = p.model_dump(mode="json")
    obs = data["devices"][0]["upper"].pop()
    obs.update(box_px=None, box_ai=None, box_valid=False, parent_device_id=None,
               candidate_parent_device_id=None, association="unassigned", row="unassigned")
    data["unassigned"].append(obs)
    from inspection_engine import PerceptionV2
    p = PerceptionV2.model_validate(data)
    s, plan = plan_for(p, rgb)
    t = next(t for t in plan.targets if t.obs_id == obs["obs_id"])
    assert "localization" in t.tasks and t.skip_reason == "no_safe_region" and t.roi_id is None
    assert not plan.batches


def test_missing_localization_uses_unique_validated_row(scene):
    p, rgb = scene
    data = p.model_dump(mode="json")
    obs = data["devices"][0]["upper"][0]
    obs.update(box_px=None, box_ai=None, box_valid=False)
    from inspection_engine import PerceptionV2
    p = PerceptionV2.model_validate(data)
    s, plan = plan_for(p, rgb)
    t = next(t for t in plan.targets if t.obs_id == obs["obs_id"])
    assert t.decision == "verify" and t.anchor_px is None and "localization" in t.tasks
    assert t.region_px and t.region_px != (0, 0, 800, 800)
    roi = next(r for r in plan.rois if r.roi_id == t.roi_id)
    source = (120, 230, 180, 290)
    box = map_box(source, roi.source_to_roi, roi.width, roi.height)
    f = Finding(obs_id=t.obs_id, roi_id=t.roi_id, box=box)
    assert next(d for d in reconcile(plan, p, s, {t.obs_id: f}) if d.obs_id == t.obs_id).outcome == "resolved"


@pytest.mark.parametrize("raw", ["not json", '{"findings":[],"findings":[]}',
    '{"findings":[{"obs_id":"wrong","roi_id":"R001"}]}',
    '{"findings":[{"obs_id":"D01-ID","roi_id":"R001","box":[true,0,1,2]}]}'])
def test_invalid_provider_output_never_resolves(scene, raw):
    p, rgb = scene
    uncertain(p)
    s, plan = plan_for(p, rgb)
    result = run(execute_plan(plan, p, s, rgb, ScriptedClient(raw=raw)))
    assert result.calls[0].outcome == "invalid"
    assert result.decisions[0].outcome == "failed" and result.needs_review


def test_failure_deadline_and_no_requery(scene):
    p, rgb = scene
    uncertain(p)
    s, plan = plan_for(p, rgb)
    error = AbbyNetworkError("secret should never appear")
    error.attempts, error.retries = 3, 2
    client = ScriptedClient(failure=error)
    evidence = run(execute_plan(plan, p, s, rgb, client))
    assert len(client.calls) == 1 and evidence.calls[0].attempts == 3
    assert "secret should never appear" not in evidence.model_dump_json()
    client = ScriptedClient()
    evidence = run(execute_plan(plan, p, s, rgb, client, deadline=time.monotonic() - 1))
    assert not client.calls and evidence.calls[0].outcome == "deadline"


@pytest.mark.parametrize("status,body", [(500, {"error": "server error"}),
                                        (400, {"error": "response_format json_object not supported"})])
def test_http_attempt_budget_covers_retries_and_json_fallback(scene, status, body):
    import httpx
    from inspection_engine.abby_client import AbbyClient
    from .conftest import TEST_KEY

    p, rgb = scene
    uncertain(p)
    s, plan = plan_for(p, rgb, max_http_attempts=1)
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(status, json=body)
    async def go():
        async with AbbyClient(Settings(api_key=TEST_KEY), transport=httpx.MockTransport(handler)) as client:
            return await execute_plan(plan, p, s, rgb, client)
    evidence = run(go())
    assert len(requests) == evidence.calls[0].attempts == 1
    assert evidence.calls[0].outcome == "failed"


def test_noncompliant_client_and_unknown_attempt_counts_are_reported(scene):
    p, rgb = scene
    uncertain(p)
    s, plan = plan_for(p, rgb, max_http_attempts=1)
    evidence = run(execute_plan(plan, p, s, rgb, ScriptedClient()))
    assert evidence.calls[0].error_code == "client_attempt_budget_exceeded"
    assert evidence.needs_review
    evidence = run(execute_plan(plan, p, s, rgb, ScriptedClient(failure=RuntimeError("private"))))
    assert not diagnostics(evidence)["http_attempts_complete"]
    assert "private" not in evidence.model_dump_json()


def test_persistence_tampering_and_evaluation(scene, tmp_path):
    p, rgb = scene
    uncertain(p)
    s, plan = plan_for(p, rgb)
    evidence = run(execute_plan(plan, p, s, rgb, ScriptedClient()))
    file = save_evidence(evidence, tmp_path / "evidence.json")
    assert load_evidence(file) == evidence
    with pytest.raises(FileExistsError):
        save_evidence(evidence, file)
    data = evidence.model_dump(mode="json")
    data["decisions"][0]["outcome"] = "confirmed"
    with pytest.raises(ValueError, match="integrity"):
        load_evidence(data)
    altered = plan.model_dump(mode="json")
    altered["config"]["max_calls"] = 20
    with pytest.raises(ValueError, match="integrity"):
        load_plan(altered)
    truth = VerificationTruth.model_validate({"image_sha256": p.image.sha256, "verified": True,
        "targets": [{"obs_id": "D01-ID", "text": "X1"}]})
    scores = evaluate(truth, p, s, evidence)
    assert scores["metrics"]["text"]["primary"]["predicted"] == 0
    assert scores["metrics"]["text"]["accepted"]["correct"] == 1
    with pytest.raises(ValueError):
        evaluate(truth.model_copy(update={"image_sha256": "0" * 64}), p, s, evidence)


def test_association_uses_context_and_never_text_prefix():
    rgb = np.random.default_rng(9).integers(25, 230, (1000, 1000, 3), dtype=np.uint8)
    p = perception(dev([100, 300, 250, 600], "X1", upper=[("-X2-1", [220, 230, 280, 290])]),
                   dev([250, 300, 400, 600], "X2"))
    p.image.sha256 = rgb_sha256(rgb)
    s, plan = plan_for(p, rgb)
    a = s.associations[0]
    assert not plan.targets
    plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True), required_tasks={a.obs_id: ("association",)})
    t = next(t for t in plan.targets if t.obs_id == a.obs_id)
    assert a.status.value == "ambiguous" and "association" in t.tasks
    assert set(t.candidate_devices) == {"D01", "D02"}
    assert t.region_px[0] <= 100 and t.region_px[2] >= 400 and t.region_px[3] >= 600
    f = Finding(obs_id=t.obs_id, roi_id=t.roi_id, text="-X2-1", parent_device_obs_id="D01",
                row="upper", connection_visible=False)
    assert reconcile(plan, p, s, {t.obs_id: f})[0].outcome == "unresolved"
    f = f.model_copy(update={"connection_visible": True})
    decision = reconcile(plan, p, s, {t.obs_id: f})[0]
    assert decision.outcome == "resolved" and not decision.review_required
    f = f.model_copy(update={"parent_device_obs_id": "D02"})
    assert reconcile(plan, p, s, {t.obs_id: f})[0].outcome == "conflict"
    f = f.model_copy(update={"parent_device_obs_id": "D99"})
    assert reconcile(plan, p, s, {t.obs_id: f})[0].outcome == "unresolved"


def test_duplicate_checks_keep_both_original_observations():
    rgb = np.random.default_rng(8).integers(25, 230, (1000, 1000, 3), dtype=np.uint8)
    p = perception(dev([100, 300, 250, 600], "X1",
        upper=[("a", [120, 230, 180, 290]), ("a", [121, 231, 181, 291])]))
    p.image.sha256 = rgb_sha256(rgb)
    s, plan = plan_for(p, rgb)
    assert not plan.targets
    plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True),
                      required_tasks={p.devices[0].upper[0].obs_id: ("duplicate_check",)})
    t = next(t for t in plan.targets if "duplicate_check" in t.tasks)
    assert len(t.related_observations) == 1
    f = finding_for(plan, t, duplicate_status="distinct", duplicate_of=t.related_observations[0])
    decision = next(d for d in reconcile(plan, p, s, {t.obs_id: f}) if d.obs_id == t.obs_id)
    duplicate = next(task for task in decision.tasks if task.task == "duplicate_check")
    assert duplicate.outcome == "resolved" and not duplicate.review_required
    assert len(p.devices[0].upper) == 2


def test_structure_and_missing_label_use_device_context(scene):
    p, rgb = scene
    d = p.devices[0]
    d.boundary = "ambiguous"
    d.visibility.status = "uncertain"
    d.device_id.label_visibility = "uncertain"
    d.device_id.text = None
    d.device_id.status = "unavailable"
    d.device_id.box_px = d.device_id.box_ai = None
    d.device_id.box_valid = False
    s, plan = plan_for(p, rgb)
    label = next(t for t in plan.targets if t.obs_id == d.device_id.obs_id)
    assert all(t.obs_id != d.obs_id for t in plan.targets)
    plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True), required_tasks={d.obs_id: ("device_structure",)})
    structure = next(t for t in plan.targets if t.obs_id == d.obs_id)
    assert label.anchor_px is None and label.region_px[0] <= d.device.box_px[0]
    assert structure.tasks == ("device_structure",)
    f = finding_for(plan, structure, device_visibility="visible", boundary="clear")
    decision = next(d for d in reconcile(plan, p, s, {structure.obs_id: f}) if d.obs_id == structure.obs_id)
    assert decision.outcome == "resolved" and not decision.review_required


def test_slot_reference_must_be_valid_and_mapped(scene):
    p, rgb = scene
    s = analyze_spatial(p)
    model = generate_terminal_slot_model(p, s, reference_id="gold", reference_version="1")
    cfg = AdaptiveConfig(enabled=True)
    with pytest.raises(ValueError):
        build_plan(p, s, rgb, cfg, reference_model=model)
    with pytest.raises(ReferenceMismatchError):
        build_plan(p, s, rgb, cfg, reference_model=model, device_mapping={"REF-D01": "D01"},
                   expected_reference=("wrong", "1"))
    plan = build_plan(p, s, rgb, cfg, reference_model=model, device_mapping={"REF-D01": "D01"},
                      expected_reference=("gold", "1"))
    assert plan.reference_model_sha256 == model.model_sha256
    assert not plan.batches, "Provisional slots cannot justify additional inference"


def test_verified_slot_only_uncertainty_does_not_trigger_an_ineffective_call():
    from .test_terminal_slots import admin, x1_two_positions

    reference = x1_two_positions()
    model = generate_terminal_slot_model(reference, analyze_spatial(reference), reference_id="gold",
        reference_version="1", admin_definitions=[
            admin("D01", row, [(0., .5), (.5, 1.)], capacity=1, expected_ferrule_count=1)
            for row in ("upper", "lower")
        ])
    p = perception(dev([100, 300, 200, 600], "X1", upper=[("a", [141, 230, 159, 290]),
        ("b", [158, 230, 192, 290])], lower=[("c", [108, 610, 142, 670]), ("d", [158, 610, 192, 670])]))
    rgb = np.random.default_rng(4).integers(25, 230, (1000, 1000, 3), dtype=np.uint8)
    p.image.sha256 = rgb_sha256(rgb)
    s = analyze_spatial(p)
    plan = build_plan(p, s, rgb, AdaptiveConfig(enabled=True), reference_model=model,
                      device_mapping={"REF-D01": "D01"}, expected_reference=("gold", "1"))
    assert not plan.targets and not plan.batches


def test_missing_label_search_has_device_context(scene):
    _, rgb = scene
    p = perception(dev([100, 300, 260, 600], "X1", label=False), width=800, height=800)
    p.image.sha256 = rgb_sha256(rgb)
    s, plan = plan_for(p, rgb)
    t = next(t for t in plan.targets if t.obs_id == "D01-ID")
    assert t.anchor_px is None and t.search_px == (100, 300, 260, 600)
    roi = next(r for r in plan.rois if r.roi_id == t.roi_id)
    box = map_box((140, 420, 220, 465), roi.source_to_roi, roi.width, roi.height)
    f = Finding(obs_id=t.obs_id, roi_id=t.roi_id, box=box, text="X1", ocr_status="ok", visibility="readable")
    assert reconcile(plan, p, s, {t.obs_id: f})[0].outcome == "resolved"


def test_orientation_corrected_source_is_bound_to_original_bytes(scene):
    import io
    from PIL import Image
    from inspection_engine.image_processing import load_image
    from spatial_engine.images import load_bound_image

    p, rgb = scene
    image = Image.fromarray(rgb)
    exif = image.getexif()
    exif[274] = 6
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    encoded = buffer.getvalue()
    loaded = load_image(encoded, settings=Settings())
    p.image.sha256 = loaded.sha256
    assert np.array_equal(load_bound_image(encoded, p.image), loaded.as_array())
    uncertain(p)
    s = analyze_spatial(p)
    plan = build_plan(p, s, encoded, AdaptiveConfig(enabled=True))
    assert plan.batches
    with pytest.raises(ReferenceMismatchError):
        build_plan(p, s, rgb, AdaptiveConfig(enabled=True))


@pytest.mark.parametrize("enabled,unclear,expected", [(False, True, 1), (True, False, 1), (True, True, 2)])
def test_full_engine_preserves_one_primary_completion(enabled, unclear, expected):
    d = raw_device("X1")
    if unclear:
        d["label"].update(text=None, status="unreadable")
    client = ScriptedClient(primary=raw_response(d))
    rgb = np.random.default_rng(1).integers(25, 230, (600, 900, 3), dtype=np.uint8)
    engine = AdaptiveInspectionEngine(Settings(), config=AdaptiveConfig(enabled=enabled), client=client)
    result = engine.inspect_sync(rgb, AdvancedInspectionOptions(color_space="RGB", annotate=False))
    assert result.spatial is not None and result.verification is not None
    assert len(client.calls) == expected
    assert not client.calls[0]["text"].startswith("Verify these targets")
    assert result.primary.perception.metrics.verification_calls == 0
    assert result.verification.source == result.spatial.source


def test_cli_offline_and_live_authorization(scene, tmp_path, capsys):
    import cv2
    from inspection_engine.image_processing import load_image

    p, rgb = scene
    uncertain(p)
    image = tmp_path / "crop.png"
    cv2.imwrite(str(image), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    loaded = load_image(image, settings=Settings())
    p.image.sha256 = loaded.sha256
    p.image.name = image.name
    s = analyze_spatial(p)
    pp, sp = tmp_path / "p.json", tmp_path / "s.json"
    write_json_new(pp, p.model_dump(mode="json"))
    write_json_new(sp, s.model_dump(mode="json"))
    plan_path = tmp_path / "plan.json"
    assert cli_main(["plan", str(pp), str(sp), str(image), "--enable", "--out", str(plan_path)]) == 0
    assert load_plan(plan_path).batches
    out = tmp_path / "verification.json"
    assert cli_main(["verify", str(pp), str(sp), str(image), "--enable", "--out", str(out)]) == 2
    assert not out.exists() and "--allow-live" in capsys.readouterr().err
    assert cli_main(["verify", str(pp), str(sp), str(image), "--out", str(out)]) == 0
    assert cli_main(["diagnostics", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["started_completions"] == 0
    assert cli_main(["verify", str(pp), str(sp), str(image), "--out", str(out)]) == 2
