"""Operator policy, positive evidence, and offline verification regressions."""
import hashlib
import json
from dataclasses import replace

import numpy as np

from adaptive_verification import AdaptiveConfig, build_plan
from hierarchical_comparison import Verdict, render_comparison
from hierarchical_comparison.wiring import WiringComparator
from inspection_engine.issue_policy import (TECHNICAL_CODES, operator_perception_notes, perception_attention,
                                            redundant_ferrule_observations)
from hierarchical_comparison.synthetic import FerruleSpec
from inspection_engine.v2_schemas import IssueCode
from spatial_engine import analyze_spatial
from spatial_engine.images import rgb_sha256
from tests.spatial_helpers import dev, perception
from webapp.services.review_presentation import report_presentation

from .helpers import diagnostic_codes as codes, run, tb, two, v5


def test_all_technical_codes_are_excluded_from_decisions_and_annotations(monkeypatch):
    case = v5(two(), two(), tag="policy-all")
    baseline = run(case)
    original = WiringComparator._global_findings_v2
    compare_row = WiringComparator._compare_row

    def add_diagnostics(self):
        original(self)
        for code in sorted(TECHNICAL_CODES):
            fid = self.f.add(code, "test_diagnostic", "Technical observation", evidence="uncertain")
            self._attach(self.pairings[0], fid)

    def add_row_diagnostics(self, rw):
        compare_row(self, rw)
        rw.finding_ids.append(self.f.add("PARTIAL_VISIBILITY", "test_row", "Visibility estimate", evidence="uncertain"))

    monkeypatch.setattr(WiringComparator, "_global_findings_v2", add_diagnostics)
    monkeypatch.setattr(WiringComparator, "_compare_row", add_row_diagnostics)
    result = run(case)
    assert result.status == Verdict.PASS and not result.findings
    assert TECHNICAL_CODES <= {d.code for d in result.diagnostics}
    assert result.summary.incomplete_findings == result.summary.defects == result.wiring_summary.rows_incomplete == 0
    assert not any("review" in k for k in result.summary.model_dump())
    assert all(not d.finding_ids for d in result.devices)
    assert not report_presentation(result)["issues"]
    assert np.array_equal(render_comparison(baseline, case.inspection_image), render_comparison(result, case.inspection_image))
    assert type(result).model_validate_json(result.to_json()).status == Verdict.PASS


def test_partial_estimate_can_match_complete_local_evidence():
    ref = two()
    result = run(v5(ref, [ref[0], replace(ref[1], partial=True, fraction=0.5)], tag="policy-partial"))
    assert result.status == Verdict.PASS, result.status_reason
    assert all(r.status == "MATCH" for d in result.wiring for r in (d.upper, d.lower))
    assert not (set(codes(result)) & TECHNICAL_CODES)


def test_required_ocr_and_empty_rows_remain_inconclusive():
    ref = two()
    damaged = [replace(ref[0], upper=(replace(ref[0].upper[0], text=None, status="occluded"),
                                      *ref[0].upper[1:])), ref[1]]
    result = run(v5(ref, damaged, tag="policy-occluded"))
    assert result.status == Verdict.INCOMPLETE and "OCCLUSION" in codes(result)
    hidden = [replace(ref[0], rows=("present", "not_visible")), ref[1]]
    # The row is nonempty in the reference and cannot be confirmed from a hidden view.
    assert run(v5(ref, hidden, tag="policy-hidden")).status != Verdict.PASS


def test_lost_extraction_evidence_cannot_pass():
    case = v5(two(), two(), tag="policy-truncated")
    metadata = json.loads(case.kwargs["inspection"])
    for key in ("perception", "original_perception"):
        metadata[key]["issues"].append({"code": "RESPONSE_TRUNCATED", "message": "Response truncated"})
    spatial = analyze_spatial(metadata["original_perception"])
    result = run(case, inspection=json.dumps(metadata).encode(), inspection_spatial=spatial)
    assert result.status != Verdict.PASS
    assert any(f.reason_code == "extraction_lost_observations" for f in result.findings)


def test_distinct_extra_is_confirmed_even_with_partial_visibility_estimate():
    ref = [tb(100, 400, "X1", ["A", "B", None])]
    inspection = [replace(tb(100, 400, "X1", ["A", "B", "C"]), partial=True, fraction=0.5)]
    result = run(v5(ref, inspection, tag="policy-extra"))
    assert result.status == Verdict.FAIL and "EXTRA_FERRULE" in codes(result, "defect")


def test_policy_version_changes_fingerprint_and_preserves_integrity():
    case = v5(two(), two(), tag="policy-fingerprint")
    result = run(case)
    assert result.algorithm_version.endswith("3.0.0")
    payload = {"algorithm": result.algorithm_version, "config": result.config_sha256,
               "evidence": result.evidence.model_dump(mode="json"), "signature": result.signature.signature_sha256,
               "absence": None}
    previous = {**payload, "algorithm": "panelsight.hierarchical_comparison.algorithm.2.0.0"}
    assert hashlib.sha256(json.dumps(previous, sort_keys=True).encode()).hexdigest() != result.fingerprint
    assert run(case, inspection_image=case.kwargs["inspection_image"] + b"bad").status == Verdict.ERROR


def test_diagnostic_flags_do_not_request_abby_or_inflate_panel_attention():
    rgb = np.random.default_rng(5).integers(25, 230, (800, 800, 3), dtype=np.uint8)
    p = perception(dev([100, 300, 260, 600], "X1", upper=[("A", [120, 230, 180, 290])]),
                   width=800, height=800)
    p.image.sha256 = rgb_sha256(rgb)
    p.devices[0].boundary = "ambiguous"
    p.devices[0].visibility.status = "uncertain"
    p.devices[0].upper[0].issues = [IssueCode.DUPLICATE_DETECTION]
    spatial = analyze_spatial(p)
    plan = build_plan(p, spatial, rgb, AdaptiveConfig(enabled=True))
    assert not plan.targets and not plan.batches
    data = p.model_dump(mode="json")
    data["image_quality"]["warnings"] = ["blur_below_threshold"]
    data["issues"] = [{"code": "DUPLICATE_DETECTION", "severity": "review"}]
    assert perception_attention(data) == (0, 0)
    data["devices"][0]["upper"][0]["status"] = "occluded"
    assert perception_attention(data)[1] == 1


def test_processing_notes_do_not_expose_review_flags():
    notes = operator_perception_notes({"issues": [
        {"code": "PARTIAL_DEVICE", "message": "Partial"},
        {"code": "DUPLICATE_DETECTION", "message": "Duplicate"},
        {"code": "UNREADABLE_FERRULE", "message": "Unreadable"}],
        "model_issues": ["partial_visibility", "uncertain_device_type"]})
    assert notes == {"status": "INCOMPLETE"}


def test_identical_unreadable_repeat_needs_no_extra_verification():
    ref = two()
    repeat = FerruleSpec(None, ref[0].upper[0].box, status="unreadable")
    case = v5(ref, ref, tag="policy-repeat", inspection_unassigned=[repeat])
    result = run(case)
    assert result.status == Verdict.PASS and not result.findings
    original = json.loads(case.kwargs["inspection"])["original_perception"]
    assert perception_attention(original) == (0, 0)
    plan = build_plan(original, case.inspection_spatial, case.inspection_image, AdaptiveConfig(enabled=True))
    assert not plan.targets and not plan.batches
    observations = [
        {"kind": "ferrule", "obs_id": str(i), "box_valid": True, "box_px": [1, 1, 10, 10],
         "status": status, "text": text} for i, (status, text) in enumerate(
            [("ok", "A"), ("ok", "B"), ("unreadable", None)])]
    assert not redundant_ferrule_observations(observations)
