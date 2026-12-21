"""Evidence integrity, historical compatibility, absence verification, approval, calibration,
determinism and immutability."""
import asyncio
import copy
import json
from dataclasses import replace

import pytest

from adaptive_verification.absence import AbsenceConfig, build_absence_plan, execute_absence_plan
from hierarchical_comparison import HierarchicalComparisonResult, Verdict
from hierarchical_comparison.schemas import Summary
from hierarchical_comparison.approval import approval_from_payload, wiring_proposal
from hierarchical_comparison.schemas_v2 import HierarchicalComparisonResultV2, WiringSummary
from hierarchical_comparison.signature import SignatureError, build_wiring_signature
from hierarchical_comparison.synthetic import approval_for, build_case, with_signature
from hierarchical_comparison.tolerance import calibrate, group_tolerances
from hierarchical_comparison.wiring_config import ToleranceConfig

from .helpers import FakeClient, diagnostic_codes as codes, fuses, run, tb, two, v5

ABSENT = {"region_visible": "fully_visible", "occupancy": "empty", "obstruction": False}


def _missing_case(tag):
    ref = two()
    return v5(ref, [ref[0], tb(200, 300, "X2", ["-X2-1", "-X2-2"], ["-X2-3", "-X2-4"], skip_up=(1,))], tag=tag)


def _plan(case, result, **cfg):
    return build_absence_plan(result, image_width=1000, image_height=1000, signature_sha256=case.signature.signature_sha256,
                              inspection_id=case.inspection_meta["inspection_id"], config=AbsenceConfig(enabled=True, **cfg))


def _error(r, code):
    assert r.status == Verdict.ERROR, r.status_reason
    assert codes(r) == [code] and r.devices == []


# ---------------------------------------------------------------- absence verification
def test_absence_verification_confirms_missing_ferrule_with_one_bounded_call():
    case = _missing_case("abs1")
    first = run(case)
    plan = _plan(case, first)
    client = FakeClient(ABSENT)
    evidence = asyncio.run(execute_absence_plan(plan, case.inspection_image, client))
    r = run(case, absence_verification=evidence)
    assert codes(r) == ["MISSING_FERRULE"] and r.status == Verdict.FAIL
    assert len(client.requests) == 1 and r.wiring_evidence.absence_decisions_used == 1
    assert "-X2-2" not in client.requests[0]["text"]          # expected identity is not disclosed


@pytest.mark.parametrize("answer,raw", [
    ({"region_visible": "partially_visible", "occupancy": "empty", "obstruction": False}, None),
    ({"region_visible": "fully_visible", "occupancy": "empty", "obstruction": True}, None),
    ({"region_visible": "fully_visible", "occupancy": "uncertain", "obstruction": False}, None),
    (None, ""), (None, "{}"), (None, "not json"), (None, '{"answers": []}'),
])
def test_failed_or_partial_verification_is_never_absence(answer, raw):
    case = _missing_case("abs2")
    evidence = asyncio.run(execute_absence_plan(_plan(case, run(case)), case.inspection_image, FakeClient(answer, raw)))
    r = run(case, absence_verification=evidence)
    assert "MISSING_FERRULE" not in codes(r) and r.status == Verdict.INCOMPLETE


def test_occupied_answer_and_disabled_config_make_no_absence_claim():
    case = _missing_case("abs3")
    occ = asyncio.run(execute_absence_plan(_plan(case, run(case)), case.inspection_image,
                                           FakeClient({"region_visible": "fully_visible", "occupancy": "occupied", "obstruction": False})))
    assert "MISSING_FERRULE" not in codes(run(case, absence_verification=occ))
    plan = build_absence_plan(run(case), image_width=1000, image_height=1000, signature_sha256=case.signature.signature_sha256,
                              inspection_id="INS-0001", config=AbsenceConfig(enabled=False))
    assert plan.targets == () and plan.batches == ()


def test_absence_evidence_tampering_and_binding():
    case = _missing_case("abs4")
    evidence = asyncio.run(execute_absence_plan(_plan(case, run(case)), case.inspection_image, FakeClient(ABSENT)))
    data = evidence.model_dump(mode="json")
    data["decisions"][0]["outcome"] = "occupied"
    _error(run(case, absence_verification=data), "INTEGRITY_FAILURE")
    other = _missing_case("abs4b")
    _error(run(other, absence_verification=evidence), "EVIDENCE_BINDING_MISMATCH")


def test_absence_plan_is_bounded_and_batched():
    ref = [tb(100, 700, "K", [f"-K-{i}" for i in range(1, 9)])]
    case = v5(ref, [tb(100, 700, "K", [f"-K-{i}" for i in range(1, 9)], skip_up=tuple(range(8)))], tag="many")
    case_r = run(case)
    plan = _plan(case, case_r, max_targets=5, max_targets_per_batch=2, max_calls=2)
    assert len(plan.targets) <= 4 and len(plan.batches) <= 2 and plan.skipped
    plan.require_integrity()


def test_attestation_fallback_for_signature_positions():
    case = _missing_case("att")
    first = run(case)
    f = next(x for x in first.findings if x.supporting_evidence.get("diagnostic_code") == "SUSPECTED_MISSING_FERRULE")
    att = case.attest("ferrule_slot", f.slot_ids[0], f.projected_expected_box_px)
    r = run(case, absence_attestations=[att])
    assert codes(r) == ["MISSING_FERRULE"] and r.findings[0].reason_code == "absence_attestation"


def test_missing_device_confirmed_by_device_absence_verification():
    case = v5(fuses(texts=("F1", "F2", "F3")), fuses(texts=("F1", "F2")), tag="devabs")
    first = run(case)
    evidence = asyncio.run(execute_absence_plan(_plan(case, first), case.inspection_image, FakeClient(ABSENT)))
    assert codes(run(case, absence_verification=evidence)) == ["MISSING_DEVICE"]


# ---------------------------------------------------------------- integrity
def test_tampered_signature_and_wrong_version():
    ref = two()
    case = v5(ref, ref, tag="sigtamper")
    data = case.signature.model_dump(mode="json")
    data["devices"][0]["upper"]["positions"][0]["tol_u"] = 0.5
    _error(run(case, wiring_signature=data), "INTEGRITY_FAILURE")
    other = v5(ref, ref, tag="sigother")
    _error(run(case, wiring_signature=other.signature), "EVIDENCE_BINDING_MISMATCH")
    _error(run(v5(ref, ref, tag="sigver", bound_version=2)), "REFERENCE_VERSION_MISMATCH")


def test_inspection_bound_to_other_signature_is_rejected():
    ref = two()
    case = v5(ref, ref, tag="bindx")
    meta = json.loads(case.kwargs["inspection"])
    meta["golden_reference"]["wiring_signature_sha256"] = "a" * 64
    _error(run(case, inspection=json.dumps(meta).encode()), "EVIDENCE_BINDING_MISMATCH")


def test_tampered_image_and_correction_audit_still_error():
    ref = two()
    case = v5(ref, ref, tag="imgx")
    _error(run(case, inspection_image=case.kwargs["inspection_image"] + b"\x00"), "IMAGE_HASH_MISMATCH")
    meta = json.loads(case.kwargs["inspection"])
    meta["perception"]["devices"][0]["upper"][0]["text"] = "-X9-9"
    _error(run(case, inspection=json.dumps(meta).encode()), "CORRECTION_AUDIT_INVALID")


def test_historical_reference_without_signature_keeps_phase4_behaviour():
    ref = two()
    case = build_case(ref, ref, admin=True, tag="hist")
    r = run(case)
    assert r.schema_version == "panelsight.hierarchical_comparison.v3" and r.signature is None
    assert r.status == Verdict.PASS


def _historical_data(report, version):
    data = report.to_dict()
    data["schema_version"] = f"panelsight.hierarchical_comparison.v{version}"
    data["algorithm_version"] = f"panelsight.hierarchical_comparison.algorithm.{version}.1.0"
    data["summary"] = Summary.model_validate({k: v for k, v in data["summary"].items() if k in Summary.model_fields}).model_dump()
    if version == 1:
        for key in ("signature", "wiring_evidence", "wiring", "diagnostics", "wiring_summary"):
            data.pop(key)
    else:
        data["wiring_summary"] = WiringSummary.model_validate(
            {k: v for k, v in data["wiring_summary"].items() if k in WiringSummary.model_fields}).model_dump()
    return data


def test_v1_record_round_trip_is_unchanged():
    ref = two()
    r = run(build_case(ref, ref, admin=True, tag="rt"))
    historical = HierarchicalComparisonResult.model_validate(_historical_data(r, 1))
    raw = historical.to_json()
    assert HierarchicalComparisonResult.model_validate_json(raw).to_json() == raw
    from webapp.services.reporting import parse_report
    assert parse_report(raw).to_json() == raw


def test_v2_contract_rejects_inconsistent_records():
    ref = two()
    r = run(v5(ref, ref, tag="contract"))
    data = _historical_data(r, 2)
    historical = HierarchicalComparisonResultV2.model_validate(data)
    assert HierarchicalComparisonResultV2.model_validate_json(historical.to_json()).to_json() == historical.to_json()
    bad = copy.deepcopy(data)
    bad["wiring"][0]["upper"]["status"] = "REVIEW"
    with pytest.raises(ValueError):
        HierarchicalComparisonResultV2.model_validate(bad)
    bad = copy.deepcopy(data)
    bad["wiring_summary"]["rows_match"] = 0
    with pytest.raises(ValueError):
        HierarchicalComparisonResultV2.model_validate(bad)


# ---------------------------------------------------------------- determinism and immutability
def test_deterministic_and_zero_mutation():
    case = _missing_case("det")
    snapshot = {k: (v.model_dump(mode="json") if hasattr(v, "model_dump") else copy.deepcopy(v)) for k, v in case.kwargs.items()}
    a, b = run(case), run(case)
    assert a.substantive_dict() == b.substantive_dict() and a.fingerprint == b.fingerprint
    after = {k: (v.model_dump(mode="json") if hasattr(v, "model_dump") else v) for k, v in case.kwargs.items()}
    assert after == snapshot and case.signature.verify_integrity()


def test_repeated_submission_has_identical_fingerprint():
    ref = two()
    case = v5(ref, ref, tag="idem")
    fps = {run(case).fingerprint for _ in range(5)}
    assert len(fps) == 1


# ---------------------------------------------------------------- approval and tolerances
def test_approval_requires_complete_rows_and_resolved_ocr():
    ref = two()
    case = build_case(ref, ref, admin=False, tag="appr")
    meta = case.reference_meta
    prop = wiring_proposal(meta["perception"], case.reference_spatial, case.slot_model)
    assert prop["ready"] and [r["count"] for d in prop["devices"] for r in d["rows"]] == [2, 2, 2, 2]
    assert prop["devices"][0]["rows"][0]["sequence"][0]["text"] == "-X1-1"
    approval = approval_from_payload({"wiring_approval": {"rows": approval_for(ref)["rows"]}},
                                     approved_by="a", approved_at="t")
    assert len(approval.rows) == 4
    with pytest.raises(ValueError):
        approval_from_payload({"wiring_approval": {"confirmed": False, "rows": []}}, approved_by="a", approved_at="t")
    with pytest.raises(SignatureError) as exc:
        build_wiring_signature(reviewed_perception=meta["perception"], original_perception=meta["original_perception"],
                               corrections=meta["corrections"], spatial=case.reference_spatial, slot_model=case.slot_model,
                               reference_id="GR-0001", reference_version=1,
                               approval={**approval_for(ref), "rows": approval_for(ref)["rows"][:3]})
    assert any("Confirm the lower row" in e for e in exc.value.errors)
    bad = two()
    bad[0] = replace(bad[0], upper=(bad[0].upper[0], replace(bad[0].upper[1], text=None, status="unreadable")))
    with pytest.raises(SignatureError):
        with_signature(build_case(bad, bad, admin=False, tag="apprbad"), bad)


@pytest.mark.parametrize("visibility", ["uncertain", "partial", "not_visible", "empty"])
def test_unresolved_reference_row_is_not_approved(visibility):
    ref = two()
    ref[0] = replace(ref[0], rows=(visibility, "present"))
    case = build_case(ref, ref, admin=False, tag="row-" + visibility)
    meta = case.reference_meta
    proposal = wiring_proposal(meta["perception"], case.reference_spatial, case.slot_model)
    assert proposal["devices"][0]["rows"][0]["proposed_completeness"] is None
    with pytest.raises(SignatureError, match="visibility"):
        with_signature(case, ref)


def test_signature_preserves_order_geometry_and_does_not_fabricate_terminals():
    ref = two()
    sig = v5(ref, ref, tag="sig").signature
    d = sig.devices[0]
    assert [p.ferrules[0].text for p in d.upper.positions] == ["-X1-1", "-X1-2"]
    assert d.upper.terminal_basis == "none" and all(p.verified_terminal is None for p in d.upper.positions)
    assert all(p.tol_u <= p.separation_bound_u for p in d.upper.positions if p.separation_bound_u)
    admin = v5(ref, ref, tag="sigadmin", admin=True).signature
    assert admin.devices[0].upper.terminal_basis == "admin_confirmed"


def test_tolerances_keep_neighbours_distinguishable():
    cfg = ToleranceConfig()
    tols = group_tolerances([0.1, 0.15, 0.4], [0.3, 0.3, 0.3], [0.2, 0.2, 0.2], cfg)
    assert tols[0].tol_u + tols[1].tol_u < 0.05 + 1e-9
    assert all(cfg.min_v <= t.tol_v <= cfg.max_v for t in tols)


def test_robust_calibration_requires_verified_captures():
    cfg = ToleranceConfig()
    with pytest.raises(ValueError):
        calibrate("a" * 64, {"P": [(0.01, 0.02)] * 3}, 3, cfg)
    cal = calibrate("a" * 64, {"P": [(0.01, 0.02), (0.012, 0.018), (0.009, 0.03), (0.011, 0.02), (0.2, 0.02)]}, 5, cfg)
    tu, tv = cal.positions["P"]
    assert tu < 0.05                      # one outlier does not inflate the median/MAD estimate
    assert cal.calibration_sha256 == cal.content_sha256()
