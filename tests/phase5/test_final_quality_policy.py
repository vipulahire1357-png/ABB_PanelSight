"""Regression coverage for canonical verdicts and evidence gates."""
import asyncio
import logging
from dataclasses import replace
from unittest.mock import patch

import pytest

from adaptive_verification.absence import AbsenceConfig, build_absence_plan, execute_absence_plan
from comparison_engine import compare
from comparison_engine import synthetic as single
from inspection_engine import AdvancedInspectionEngine, AdvancedInspectionOptions, InspectionEngine, InspectionOptions, Settings
from inspection_engine.image_processing import QualityReport
from inspection_engine.quality_policy import DEFECT_CODES, decision, panel_decision, quality_label, recapture_reason
from inspection_engine.schemas import ImageQuality, ProcessingStatus
from tests.conftest import FakeClient as PerceptionClient, make_synthetic_image, synthetic_response
from .helpers import FakeClient, fuses, mcb, run, tb, two, v5


def scenario(code):
    ref = two()
    observed = list(ref)
    admin = False
    absence = False
    if code == "WRONG_DEVICE_TYPE":
        ref, observed = [mcb()], [replace(mcb(), device_type="fuse")]
    elif code == "WRONG_DEVICE_LABEL":
        observed[0] = replace(ref[0], label="X7")
    elif code == "SWAPPED_DEVICE_LABELS":
        observed = [replace(ref[0], label="X2"), replace(ref[1], label="X1")]
    elif code == "MISSING_DEVICE_LABEL":
        observed[0] = replace(ref[0], label=None, label_state="absent")
    elif code == "MISSING_DEVICE":
        ref, observed, absence = fuses(texts=("F1", "F2", "F3")), fuses(texts=("F1", "F2")), True
    elif code == "EXTRA_DEVICE":
        ref, observed = fuses(texts=("F1", "F2")), fuses(texts=("F1", "F2", "F3"))
    elif code == "WRONG_FERRULE_ID":
        observed[0] = tb(100, 200, "X1", ["-X1-1", "Z"], ["-X1-3", "-X1-4"])
    elif code == "SWAPPED_FERRULES":
        observed[0] = tb(100, 200, "X1", ["-X1-2", "-X1-1"], ["-X1-3", "-X1-4"])
    elif code == "FERRULE_WRONG_DEVICE":
        observed = [tb(100, 200, "X1", ["-X1-1", "-X2-2"], ["-X1-3", "-X1-4"]),
                    tb(200, 300, "X2", ["-X2-1", None], ["-X2-3", "-X2-4"])]
    elif code == "FERRULE_WRONG_ROW":
        observed[0] = tb(100, 200, "X1", ["-X1-1", None], ["-X1-3", "-X1-2"])
    elif code == "WRONG_TERMINAL_POSITION":
        ref, observed, admin = [tb(100, 400, "X1", ["A", "B", "C", None])], [tb(100, 400, "X1", ["A", "B", None, "C"])], True
    elif code == "MISSING_FERRULE":
        observed[0] = tb(100, 200, "X1", ["-X1-1", None], ["-X1-3", "-X1-4"])
        absence = True
    elif code == "EXTRA_FERRULE":
        ref = [tb(100, 400, "X1", ["A", "B", None])]
        observed = [tb(100, 400, "X1", ["A", "B", "C"])]
    return ref, observed, admin, absence


@pytest.mark.parametrize("code", sorted(DEFECT_CODES))
def test_each_canonical_defect_requires_positive_evidence(code):
    ref, observed, admin, absence = scenario(code)
    clean = run(v5(ref, ref, tag="clean-" + code, admin=admin))
    assert clean.status.value == "PASS" and not any(f.category == "defect" for f in clean.findings)
    case = v5(ref, observed, tag="defect-" + code, admin=admin)
    result = run(case)
    if absence:
        assert result.status.value == "INCOMPLETE"
        plan = build_absence_plan(result, image_width=1000, image_height=1000,
            signature_sha256=case.signature.signature_sha256, inspection_id=case.inspection_meta["inspection_id"],
            config=AbsenceConfig(enabled=True))
        evidence = asyncio.run(execute_absence_plan(plan, case.inspection_image,
            FakeClient({"region_visible": "fully_visible", "occupancy": "empty", "obstruction": False})))
        result = run(case, absence_verification=evidence)
    assert result.status.value == "FAIL", result.status_reason
    assert code in {f.code for f in result.findings if f.category == "defect"}
    repeated = run(case, **({"absence_verification": evidence} if absence else {}))
    assert [f.model_dump() for f in result.findings] == [f.model_dump() for f in repeated.findings]


@pytest.mark.parametrize("quality,expected", [
    ({"blur_score": 19.99}, "blurred"), ({"dark_fraction": .6001}, "dark"),
    ({"clipped_fraction": .5001}, "overexposed"),
    ({"blur_score": 20, "dark_fraction": .6, "clipped_fraction": .5}, None),
])
def test_quality_thresholds(quality, expected):
    reason = recapture_reason(ImageQuality(**quality))
    assert (expected in reason) if expected else reason is None


@pytest.mark.parametrize("hierarchical", [False, True])
def test_quality_gate_precedes_provider_call(hierarchical):
    quality = QualityReport(blur_score=5, mean_brightness=100, clipped_fraction=0, dark_fraction=0, warnings=[])
    client = PerceptionClient(primary=synthetic_response())
    engine = (AdvancedInspectionEngine if hierarchical else InspectionEngine)(Settings(api_key="k" * 12), client=client)
    with patch("inspection_engine.image_processing.assess_quality", return_value=quality):
        options = AdvancedInspectionOptions(color_space="RGB") if hierarchical else InspectionOptions(color_space="RGB")
        result = engine.inspect_sync(make_synthetic_image(), options)
    assert result.status == ProcessingStatus.ERROR and not client.calls
    assert result.perception.metrics.api_requests == 0


def test_legacy_single_device_does_not_classify_blurred_evidence():
    def blurred(perception):
        perception["image_quality"]["blur_score"] = 5
    case = single.make_case(insp_spec=replace(single.default_spec(), device_id="WRONG"),
                            insp_edit=blurred, insp_original_edit=blurred)
    result = compare(*case.args())
    assert result.status.value == "INCOMPLETE"
    assert not result.defects and not result.localization and "blurred" in result.status_reason


def test_panel_policy_separates_quality_from_operations():
    assert decision(defect=True, complete=False) == "FAIL"
    assert decision(error=True, defect=True) == "ERROR"
    assert panel_decision(["PASS", "INCOMPLETE"]) == "INCOMPLETE"
    assert panel_decision(["PASS", "PENDING_COMPARISON"]) == "PENDING_COMPARISON"
    assert panel_decision(["PASS", "REPORT_UNAVAILABLE"]) == "ERROR"
    assert panel_decision(["FAIL", "INCOMPLETE"]) == "FAIL"
    assert panel_decision([]) == "INCOMPLETE"
    assert quality_label("PASS") == "MATCH" and quality_label("FAIL") == "DEFECT"
    assert quality_label("INCOMPLETE") is None and quality_label("ERROR") is None


def test_diagnostic_logging_excludes_evidence(caplog):
    from hierarchical_comparison.findings import FindingRegistry
    registry = FindingRegistry()
    registry.add("AMBIGUOUS_DEVICE_TYPE", "unresolved", "Private OCR value",
                 expected_value="private-expected", observed_value="private-observed")
    with caplog.at_level(logging.DEBUG, logger="hierarchical_comparison.findings"):
        registry.log_diagnostics()
    assert "AMBIGUOUS_DEVICE_TYPE" in caplog.text
    assert "Private OCR value" not in caplog.text
    assert "private-expected" not in caplog.text
    assert "private-observed" not in caplog.text
