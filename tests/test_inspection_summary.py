"""Offline tests for evidence-bound summaries, exclusions and OpenCV rendering."""
import asyncio
import json

import cv2
import numpy as np
import pytest

from adaptive_verification import AdaptiveConfig, verify_existing
from adaptive_verification.inspection_summary import (
    ExclusionRegion, InspectionSummary, SummaryConfig, _callout_text, annotate_summary, build_inspection_summary,
    evaluation_perception, exclusion_report, summary_markdown, summary_png,
)
from spatial_engine import SpatialError, analyze_spatial
from spatial_engine.images import rgb_sha256
from .conftest import make_response
from .spatial_helpers import dev, fer, perception


def scene():
    rgb = np.random.default_rng(42).integers(30, 220, (600, 800, 3), dtype=np.uint8)
    devices = [
        dev([90, 210, 220, 400], "X1", upper=[("wrong-prefix", [120, 150, 155, 190]),
            ("-X1-2", [170, 150, 205, 190])], lower=[("-X1-1", [120, 450, 155, 510])]),
        dev([260, 210, 390, 400], "X2", upper=[("-X2-1", [290, 150, 325, 190])],
            lower=[("-X2-1", [290, 430, 325, 465])]),
    ]
    extra = [{**fer("RAIL", [550, 485, 630, 510]), "kind": "ferrule", "row": "unassigned"}]
    p = perception(*devices, unassigned=extra, width=800, height=600)
    p.image.sha256 = rgb_sha256(rgb)
    return rgb, p, analyze_spatial(p, image=rgb)


def config():
    return SummaryConfig(ignore_regions=(ExclusionRegion(
        name="bottom_rail_strip", box_px=(0, 480, 800, 530), reason="Non-target rail label",
        kind="rail_strip"),))


def test_hierarchy_and_exact_fields_are_bound_to_source():
    rgb, p, s = scene()
    before = p.model_dump_json(), s.model_dump_json()
    summary = build_inspection_summary(p, s, image_metadata=p.image)
    assert len(summary.devices) == 2
    d = summary.devices[0]
    assert d.obs_id == "D01" and d.device_id_label.obs_id == "D01-ID"
    assert d.device_id_label.original_ocr == d.device_id_label.effective_ocr == "X1"
    assert d.device_id_label.verified_ocr is None
    assert len(d.upper) == 2 and len(d.lower) <= 1
    assert d.device_box_px == (90, 210, 220, 400)
    assert any(o.original_ocr == "wrong-prefix" and o.parent_device_id == "D01"
               and o.association_status == "provider_supported" for o in d.upper)
    assert InspectionSummary.model_validate_json(summary.model_dump_json()) == summary
    assert (p.model_dump_json(), s.model_dump_json()) == before
    assert summary.spatial_record_sha256 == s.record_sha256
    assert summary.perception_sha256 == s.source.perception_sha256


def test_rail_exclusion_preserves_overlapping_connected_ferrule():
    rgb, p, s = scene()
    summary = build_inspection_summary(p, s, image_metadata=p.image, config=config())
    decisions = {d.obs_id: d for d in summary.exclusion_decisions}
    rail = next(o for o in p.unassigned if o.text == "RAIL")
    legit = next(o for o in p.observations() if o.text == "-X1-1")
    assert decisions[rail.obs_id].disposition == "excluded"
    assert decisions[rail.obs_id].overlap == 1
    assert decisions[legit.obs_id].disposition == "review"
    assert decisions[legit.obs_id].overlap == .5
    assert [o.obs_id for o in summary.excluded_observations] == [rail.obs_id]
    filtered = evaluation_perception(p, summary)
    assert rail.obs_id not in {o.obs_id for o in filtered.observations()}
    assert legit.obs_id in {o.obs_id for o in filtered.observations()}
    assert rail.obs_id in {o.obs_id for o in p.observations()}
    audit = exclusion_report(summary)
    assert audit["summary_sha256"] == summary.summary_sha256
    assert audit["decisions"][0]["region"] == "bottom_rail_strip"


def test_exclusion_diagnostics_identify_truth_matches():
    from adaptive_verification.validation import diagnose
    from inspection_engine.v2_evaluation import VerifiedTruth

    rgb, p, s = scene()
    summary = build_inspection_summary(p, s, image_metadata=p.image, config=config())
    rail = next(o for o in p.unassigned if o.text == "RAIL")
    truth = VerifiedTruth.model_validate({"image": p.image.name, "verified": True,
        "devices": [], "ferrules": [{"box": rail.box_px, "text": "RAIL", "row": "unassigned"}]})
    findings = diagnose(p, s, truth=truth, summary=summary)
    assert findings["exclusion_truth"]["excluded_ferrules_matching_truth"] == 1
    assert findings["exclusion_truth"]["matching_observation_ids"] == [rail.obs_id]


def test_markdown_and_opencv_are_deterministic_and_do_not_draw_exclusions():
    rgb, p, s = scene()
    original = rgb.copy()
    summary = build_inspection_summary(p, s, image_metadata=p.image, config=config())
    first = annotate_summary(rgb, summary)
    assert np.array_equal(first, annotate_summary(rgb, summary))
    assert np.array_equal(rgb, original)
    assert summary_png(rgb, summary) == summary_png(rgb, summary)
    text = summary_markdown(summary)
    assert text == summary_markdown(summary) and "| terminal\\_block (D01)" in text
    assert "wrong-prefix" in text and "RAIL" not in text
    # The excluded label's rectangle is untouched in the original image area.
    assert np.array_equal(first[485:511, 550:631], cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)[485:511, 550:631])


def test_long_and_non_ascii_callouts_preserve_text():
    rgb, p, _ = scene()
    text = "Δ" + "F" * 140
    p.devices[0].device_id.text = text
    summary = build_inspection_summary(p, image_metadata=p.image)
    assert _callout_text(text).encode("ascii").decode("unicode_escape") == text
    assert summary.devices[0].device_id_label.effective_ocr == text
    overlay = annotate_summary(rgb, summary)
    assert overlay.shape[1] > rgb.shape[1]
    assert np.array_equal(overlay, annotate_summary(rgb, summary))


def test_summary_rejects_corrupted_sources_and_image():
    rgb, p, s = scene()
    summary = build_inspection_summary(p, s, image_metadata=p.image)
    changed = rgb.copy()
    changed[0, 0] = 0
    with pytest.raises(SpatialError, match="hash|Image"):
        annotate_summary(changed, summary)
    with pytest.raises(ValueError, match="metadata"):
        build_inspection_summary(p, s, image_metadata=p.image.model_copy(update={"name": "other"}))
    corrupted = s.model_copy(update={"spatial_sha256": "0" * 64})
    with pytest.raises(Exception, match="integrity|digest|hash"):
        build_inspection_summary(p, corrupted, image_metadata=p.image)
    p.devices[0].device_id.text = "altered"
    with pytest.raises(ValueError, match="match"):
        build_inspection_summary(p, s, image_metadata=p.image)
    with pytest.raises(ValueError, match="match"):
        evaluation_perception(p, summary)
    corrupted_summary = summary.model_copy(update={"image_name": "other"})
    with pytest.raises(ValueError, match="integrity"):
        summary_markdown(corrupted_summary)


def test_invalid_regions_and_device_specific_rules():
    rgb, p, s = scene()
    with pytest.raises(ValueError):
        ExclusionRegion(name="bad", box_px=(10, 20, 10, 30), reason="invalid")
    with pytest.raises(ValueError):
        ExclusionRegion(name="fractional", box_px=(0, 0, 10.5, 20), reason="invalid")
    outside = SummaryConfig(ignore_regions=(ExclusionRegion(name="outside", box_px=(0, 0, 801, 10), reason="x"),))
    with pytest.raises(ValueError, match="exceeds"):
        build_inspection_summary(p, s, image_metadata=p.image, config=outside)
    unknown = SummaryConfig(ignore_regions=(ExclusionRegion(name="unknown", box_px=(0, 0, 10, 10),
                                                          reason="x", device_ids=("D99",)),))
    with pytest.raises(ValueError, match="unknown"):
        build_inspection_summary(p, s, image_metadata=p.image, config=unknown)
    scoped = SummaryConfig(ignore_regions=(ExclusionRegion(name="scope", box_px=(0, 480, 800, 530),
        reason="only one device", device_ids=("D02",)),))
    summary = build_inspection_summary(p, s, image_metadata=p.image, config=scoped)
    assert not summary.exclusion_decisions


def test_verified_ocr_requires_supported_task_and_bound_evidence():
    rgb, p, _ = scene()
    p.devices[0].device_id.text = None
    p.devices[0].device_id.status = "unreadable"
    p.devices[0].device_id.needs_review = True
    s = analyze_spatial(p, image=rgb)

    class Client:
        async def complete(self, **kwargs):
            entries = json.loads(kwargs["text"].split("\n", 1)[1])
            return make_response(json.dumps({"findings": [
                {"obs_id": e["obs_id"], "roi_id": e["roi_id"], "box": e["target_box"],
                 "text": "X1" if e["obs_id"] == "D01-ID" else None,
                 "ocr_status": "ok" if e["obs_id"] == "D01-ID" else "unreadable",
                 "visibility": "readable" if e["obs_id"] == "D01-ID" else "inconclusive"} for e in entries]}))

    v = asyncio.run(verify_existing(p, s, rgb, AdaptiveConfig(enabled=True), client=Client()))
    before = v.model_dump_json()
    summary = build_inspection_summary(p, s, v, image_metadata=p.image)
    label = summary.devices[0].device_id_label
    assert label.original_ocr is None and label.verified_ocr == label.effective_ocr == "X1"
    projected = evaluation_perception(p, summary)
    assert projected.devices[0].device_id.text == "X1"
    assert projected.devices[0].device_id.status == "ok"
    assert p.devices[0].device_id.text is None
    assert v.model_dump_json() == before
    with pytest.raises(ValueError, match="requires spatial"):
        build_inspection_summary(p, verification=v, image_metadata=p.image)
    with pytest.raises(ValueError, match="integrity"):
        build_inspection_summary(p, s, v.model_copy(update={"evidence_sha256": "0" * 64}), image_metadata=p.image)


@pytest.mark.parametrize("count,kind", [(3, "terminal_block"), (5, "fuse"), (1, "mcb")])
def test_device_groups_are_preserved(count, kind):
    rgb = np.zeros((600, 800, 3), np.uint8)
    ds = [dev([20 + i * 150, 200, 120 + i * 150, 400], f"ID{i}", kind,
              upper=[("up", [30 + i * 150, 140, 60 + i * 150, 180])],
              lower=[("down", [30 + i * 150, 420, 60 + i * 150, 460])]) for i in range(count)]
    p = perception(*ds, width=800, height=600)
    p.image.sha256 = rgb_sha256(rgb)
    s = analyze_spatial(p, image=rgb)
    summary = build_inspection_summary(p, s, image_metadata=p.image)
    assert len(summary.devices) == count
    assert all(d.device_id_label and d.device_id_label.original_ocr == f"ID{i}"
               for i, d in enumerate(summary.devices))
    assert all(d.device_type == kind for d in summary.devices)


def test_unlabeled_and_uncertain_visibility_are_preserved():
    rgb = np.zeros((600, 800, 3), np.uint8)
    p = perception(dev([20, 100, 120, 300], label=False, fraction=.76, visibility="partial"),
                   dev([160, 100, 260, 300], label=False, fraction=.749, visibility="partial"),
                   width=800, height=600)
    p.image.sha256 = rgb_sha256(rgb)
    summary = build_inspection_summary(p, image_metadata=p.image)
    assert len(summary.devices) == len(summary.partial_devices) == 1
    assert summary.devices[0].device_id_label.effective_ocr is None
    assert summary.partial_devices[0].detection_status == "partial"
