"""Tests 18-20: identity/version binding, tamper detection, determinism and immutability."""
import copy
import hashlib
import json

import pytest

from hierarchical_comparison import HierarchicalComparisonResult, Verdict, compare_hierarchical
from hierarchical_comparison.synthetic import build_case

from .helpers import T, codes, run, slot, two_groups, verification


@pytest.fixture(scope="module")
def case():
    ref = two_groups()
    insp = two_groups(up1=("-X1-2", "-X1-1"))
    return build_case(ref, insp, tag="integrity")


def _error(result, code):
    assert result.status == Verdict.ERROR, result.status_reason
    assert codes(result) == [code] and result.devices == [] and result.summary.errors == 1


# 18
def test_incorrect_golden_reference_version(case):
    ref = two_groups()
    _error(run(build_case(ref, ref, bound_version=2, tag="v2")), "REFERENCE_VERSION_MISMATCH")
    _error(run(build_case(ref, ref, slot_model_version="7", tag="sv")), "REFERENCE_VERSION_MISMATCH")


def test_reference_identity_and_project_binding(case):
    meta = json.loads(case.kwargs["inspection"])
    meta["golden_reference"]["id"] = "GR-OTHER"
    _error(run(case, inspection=json.dumps(meta).encode()), "REFERENCE_IDENTITY_MISMATCH")
    meta = json.loads(case.kwargs["inspection"])
    meta["project"]["id"] = "PRJ-2"
    _error(run(case, inspection=json.dumps(meta).encode()), "REFERENCE_IDENTITY_MISMATCH")


# 19
def test_tampered_images_and_metadata(case):
    _error(run(case, inspection_image=case.kwargs["inspection_image"] + b"\x00"), "IMAGE_HASH_MISMATCH")
    _error(run(case, reference_image=case.kwargs["inspection_image"]), "IMAGE_HASH_MISMATCH")
    _error(run(case, golden_reference=case.kwargs["golden_reference"].replace(b"Panel-A", b"Panel-B")),
           "REFERENCE_IDENTITY_MISMATCH")
    _error(run(case, golden_reference=case.kwargs["golden_reference"] + b" "), "REFERENCE_HASH_MISMATCH")
    _error(run(case, golden_reference=b"{not json"), "INVALID_REFERENCE_METADATA")


def test_tampered_spatial_slot_model_and_bindings(case):
    spatial = case.inspection_spatial.model_dump(mode="json")
    spatial["associations"][0]["ocr_text"] = "-X9-9"
    _error(run(case, inspection_spatial=spatial), "INTEGRITY_FAILURE")
    model = case.slot_model.model_dump(mode="json")
    model["devices"][0]["upper"]["slots"][0]["capacity"] = 3
    _error(run(case, slot_model=model), "INTEGRITY_FAILURE")
    _error(run(case, inspection_spatial=case.reference_spatial), "EVIDENCE_BINDING_MISMATCH")
    _error(run(case, spatial_config={"slots": {"tolerance_fraction": 0.5}}), "CONFIGURATION_MISMATCH")


def test_tampered_perception_and_correction_audit(case):
    meta = json.loads(case.kwargs["inspection"])
    meta["perception"]["devices"][0]["upper"][0]["text"] = "-X1-1"  # unaudited edit
    _error(run(case, inspection=json.dumps(meta).encode()), "CORRECTION_AUDIT_INVALID")
    meta = json.loads(case.kwargs["inspection"])
    meta["perception"]["image"]["sha256"] = meta["original_perception"]["image"]["sha256"] = "f" * 64
    _error(run(case, inspection=json.dumps(meta).encode()), "IMAGE_HASH_MISMATCH")
    meta = json.loads(case.kwargs["inspection"])
    meta["perception"]["devices"][0]["upper"][0]["box_px"][2] += 40  # pixel/normalized disagreement
    _error(run(case, inspection=json.dumps(meta).encode()), "INVALID_INSPECTION_METADATA")
    meta = json.loads(case.kwargs["inspection"])
    meta["perception"]["status"] = meta["original_perception"]["status"] = "ERROR"
    meta["processing_status"] = "ERROR"
    _error(run(case, inspection=json.dumps(meta).encode()), "PERCEPTION_ERROR")


def test_unsupported_and_missing_evidence(case):
    meta = json.loads(case.kwargs["inspection"])
    meta["metadata_schema_version"] = "panelsight.inspection.v1"
    _error(run(case, inspection=json.dumps(meta).encode()), "UNSUPPORTED_SCHEMA")
    _error(run(case, slot_model=None), "MISSING_EVIDENCE")
    _error(run(case, inspection_image=None), "MISSING_EVIDENCE")


def test_tampered_attestation_and_verification(case):
    base = run(case)
    region = slot(base, "REF-D01-U01").projected_expected_box_px
    att = case.attest("ferrule_slot", "REF-D01-U01", region).model_dump(mode="json")
    att["verified_by"] = "someone-else"
    _error(run(case, absence_attestations=[att]), "INVALID_ATTESTATION")
    other = case.attest("ferrule_slot", "REF-D01-U01", region, inspection_image_sha256="a" * 64)
    _error(run(case, absence_attestations=[other]), "EVIDENCE_BINDING_MISMATCH")
    unknown = case.attest("ferrule_slot", "REF-D09-U01", region)
    _error(run(case, absence_attestations=[unknown]), "INVALID_ATTESTATION")
    ver = verification(case, "D01-U01", text="-X1-2").model_dump(mode="json")
    ver["decisions"][0]["finding"]["text"] = "-X1-1"
    _error(run(case, inspection_verification=ver), "INTEGRITY_FAILURE")


def test_no_corrupted_incomplete_or_unsupported_input_produces_pass():
    ref = two_groups()
    good = build_case(ref, ref, tag="nofalsepass")
    assert run(good).status == Verdict.PASS
    meta = json.loads(good.kwargs["inspection"])
    variants = [
        dict(inspection_image=good.kwargs["reference_image"]),
        dict(slot_model=good.slot_model.model_copy(update={"model_sha256": "0" * 64})),
        dict(inspection_spatial=good.reference_spatial),
        dict(reference_spatial=good.inspection_spatial),
        dict(golden_reference=json.loads(good.kwargs["golden_reference"]), reference_metadata_sha256=None),
        dict(inspection=json.dumps({**meta, "processing_status": "NEEDS_REVIEW"}).encode()),
    ]
    for kw in variants:
        assert run(good, **kw).status == Verdict.ERROR
    assert run(build_case(ref, ref, admin=False, tag="provisional")).status == Verdict.PASS
    incomplete = [build_case(ref, [ref[0]], tag="inc1"), build_case(ref, [], tag="inc3")]
    for c in incomplete:
        assert run(c).status in (Verdict.REVIEW, Verdict.FAIL)
    # A dictionary reference with only a caller-supplied digest is never silently trusted.
    r = run(good, golden_reference=json.loads(good.kwargs["golden_reference"]),
            reference_metadata_sha256=hashlib.sha256(good.kwargs["golden_reference"]).hexdigest())
    assert r.status == Verdict.ERROR and "INTEGRITY_FAILURE" in codes(r)


# 20
def test_deterministic_repeatability_and_zero_mutation(case):
    snapshot = {k: (v.model_dump(mode="json") if hasattr(v, "model_dump") else copy.deepcopy(v))
                for k, v in case.kwargs.items()}
    a, b = run(case), run(case)
    assert a.substantive_dict() == b.substantive_dict() and a.comparison_id == b.comparison_id
    assert json.dumps(a.substantive_dict(), sort_keys=True) == json.dumps(b.substantive_dict(), sort_keys=True)
    after = {k: (v.model_dump(mode="json") if hasattr(v, "model_dump") else v) for k, v in case.kwargs.items()}
    assert after == snapshot
    assert case.slot_model.verify_integrity() and case.inspection_spatial.verify_integrity()
    restored = HierarchicalComparisonResult.model_validate_json(a.to_json())
    assert restored.substantive_dict() == a.substantive_dict()


def test_result_contract_rejects_inconsistent_status(case):
    data = run(case).to_dict()
    data["status"] = "PASS"
    with pytest.raises(ValueError):
        HierarchicalComparisonResult.model_validate(data)
    data = run(case).to_dict()
    data["summary"]["defects"] = 0
    with pytest.raises(ValueError):
        HierarchicalComparisonResult.model_validate(data)


def test_paths_are_accepted(tmp_path, case):
    paths = {}
    for name, value in case.kwargs.items():
        p = tmp_path / name
        p.write_bytes(value if isinstance(value, bytes) else value.model_dump_json().encode())
        paths[name] = str(p)
    r = compare_hierarchical(**paths, created_at=T)
    assert r.substantive_dict()["findings"] == run(case).substantive_dict()["findings"]
