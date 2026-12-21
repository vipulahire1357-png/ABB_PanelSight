"""Regression coverage for the current operator classifications and evidence boundaries."""
from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from hierarchical_comparison import Verdict, render_comparison
from hierarchical_comparison.schemas import Finding, HierarchicalComparisonResult, compute_summary
from hierarchical_comparison.schemas_v3 import ESSENTIAL_DEFECTS
from hierarchical_comparison.visualization import GREEN, RED
from webapp.services.reporting import parse_report
from webapp.services.review_presentation import report_presentation

from .helpers import codes, run, tb, two, v5


def test_complete_evidence_matches_despite_type_estimate_and_has_green_annotations():
    reference = two()
    inspection = [replace(reference[0], device_type="fuse"), reference[1]]
    case = v5(reference, inspection, tag="two-class-match")
    result = run(case)
    assert result.status == Verdict.PASS and not result.findings
    assert not any("review" in key for key in result.summary.model_dump())
    assert not any("review" in key for key in result.wiring_summary.model_dump())
    boxes = report_presentation(result)["boxes"]
    assert boxes["inspection"] and all(b["tone"] == "pass" for b in boxes["inspection"])
    image = render_comparison(result, case.inspection_image, legend=False)
    assert np.any(np.all(image == GREEN, axis=2))


def test_confirmed_wrong_id_is_red_and_incomplete_evidence_is_not_a_defect():
    reference = two()
    wrong = [tb(100, 200, "X1", ["-OTHER", "-X1-2"], ["-X1-3", "-X1-4"]), reference[1]]
    case = v5(reference, wrong, tag="two-class-defect")
    result = run(case)
    assert result.status == Verdict.FAIL
    assert set(codes(result, "defect")) <= ESSENTIAL_DEFECTS
    assert "WRONG_FERRULE_ID" in codes(result, "defect")
    assert any(b["tone"] == "defect" for b in report_presentation(result)["boxes"]["inspection"])
    assert np.any(np.all(render_comparison(result, case.inspection_image, legend=False) == RED, axis=2))

    missing = [reference[0], tb(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"], skip_up=(1,))]
    incomplete = run(v5(reference, missing, tag="two-class-incomplete"))
    assert incomplete.status == Verdict.INCOMPLETE and not codes(incomplete, "defect")
    assert all(f.code == "INSPECTION_INCOMPLETE" for f in incomplete.findings)
    assert all(b["tone"] == "pass" for b in report_presentation(incomplete)["boxes"]["inspection"])


def test_current_contract_rejects_review_verdict():
    reference = two()
    result = run(v5(reference, reference, tag="two-class-schema"))
    data = result.to_dict()
    data["status"] = "REVIEW"
    with pytest.raises(ValidationError):
        type(result).model_validate(data)


def test_historical_review_report_remains_readable_without_rewriting_or_yellow_boxes():
    finding = Finding(finding_id="F-old", code="SUSPECTED_MISSING_FERRULE", category="review",
                      evidence="suspected", reason_code="unconfirmed_absence", message="Absence was unconfirmed.")
    draft = HierarchicalComparisonResult.model_construct(findings=[finding], devices=[], correspondences=[])
    report = HierarchicalComparisonResult(comparison_id="old", fingerprint="old", created_at="2026-01-01T00:00:00Z",
        config_version="old", config_sha256="old", status=Verdict.REVIEW, status_reason="Historical result",
        findings=[finding], summary=compute_summary(draft))
    raw = report.to_json()
    restored = parse_report(raw)
    assert restored.to_json() == raw
    presentation = report_presentation(restored)
    assert presentation["issue_categories"] == {"incomplete"}
    assert not any(b["tone"] not in ("pass", "defect") for boxes in presentation["boxes"].values() for b in boxes)
