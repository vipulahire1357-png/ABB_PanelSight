"""Evidence and identity validation (mandatory items 47-52 and related integrity rules)."""
import copy
import json

import pytest

from comparison_engine import ComparisonEngine, ComparisonStatus
from comparison_engine import synthetic as syn
from comparison_engine.input_validation import load_image, load_metadata
from comparison_engine.exceptions import EvidenceError
from tests.comparison.helpers import codes

ENGINE = ComparisonEngine()


def rebuild(case, insp_mut=None, ref_mut=None):
    ref = copy.deepcopy(case.ref_meta)
    if ref_mut:
        ref_mut(ref)
    ref_bytes = syn.dumps(ref)
    insp = copy.deepcopy(case.insp_meta)
    insp["golden_reference"]["metadata_sha256"] = syn.sha(ref_bytes)
    if insp_mut:
        insp_mut(insp)
    return ref_bytes, syn.dumps(insp)


def error_code(*args, **kw):
    r = ENGINE.compare(*args, **kw)
    assert r.status == ComparisonStatus.ERROR
    assert not r.defects and not r.review_issues
    return codes(r.errors)[0]


def test_47_wrong_golden_reference_id():
    case = syn.make_case()
    ref, insp = rebuild(case, insp_mut=lambda i: i["golden_reference"].__setitem__("id", "99999999-9999-4999-8999-999999999999"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "REFERENCE_IDENTITY_MISMATCH"


def test_project_and_device_class_must_match():
    case = syn.make_case()
    ref, insp = rebuild(case, insp_mut=lambda i: i["project"].__setitem__("id", "00000000-0000-4000-8000-000000000000"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "REFERENCE_IDENTITY_MISMATCH"
    ref, insp = rebuild(case, insp_mut=lambda i: i["device_class"].__setitem__("name", "Other"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "REFERENCE_IDENTITY_MISMATCH"


def test_48_wrong_reference_version():
    case = syn.make_case()
    ref, insp = rebuild(case, insp_mut=lambda i: i["golden_reference"].__setitem__("version", 2))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "REFERENCE_VERSION_MISMATCH"


def test_49_reference_metadata_hash_mismatch():
    case = syn.make_case()
    tampered = case.golden_reference.replace(b'"admin_name": "Synthetic Admin"', b'"admin_name": "Someone Else"')
    assert tampered != case.golden_reference
    assert error_code(tampered, case.inspection, case.reference_image, case.inspection_image) == "REFERENCE_HASH_MISMATCH"


def test_reference_image_digest_binding_and_hash():
    case = syn.make_case()
    other = syn.make_case(insp_spec=syn.Spec(upper=["Q"], lower=["R"]))
    assert error_code(case.golden_reference, case.inspection, other.inspection_image, case.inspection_image) == "IMAGE_HASH_MISMATCH"


def test_50_inspection_image_hash_mismatch():
    case = syn.make_case()
    other = syn.make_case(transform=syn.T(1, 0), out_size=(900, 600))
    assert error_code(case.golden_reference, case.inspection, case.reference_image, other.inspection_image) == "IMAGE_HASH_MISMATCH"


def test_51_missing_image_file(tmp_path):
    case = syn.make_case()
    assert error_code(case.golden_reference, case.inspection, case.reference_image, tmp_path / "missing.png") == "MISSING_EVIDENCE"
    assert error_code(case.golden_reference, case.inspection, case.reference_image, None) == "MISSING_EVIDENCE"
    assert error_code(case.golden_reference, case.inspection, case.reference_image, b"not an image") == "MISSING_EVIDENCE"


def test_52_unsupported_schema():
    case = syn.make_case()
    ref, insp = rebuild(case, insp_mut=lambda i: i.__setitem__("metadata_schema_version", "panelsight.inspection.v9"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "UNSUPPORTED_SCHEMA"
    ref, insp = rebuild(case, ref_mut=lambda r: r.__setitem__("metadata_schema_version", "x"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "UNSUPPORTED_SCHEMA"


def test_image_dimensions_must_match_perception():
    case = syn.make_case()
    ref, insp = rebuild(case, insp_mut=lambda i: i["perception"]["image"].__setitem__("original_width", 901) or
                        i["original_perception"]["image"].__setitem__("original_width", 901))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "INVALID_INSPECTION_METADATA"


def test_duplicate_observation_ids_and_invalid_perception_rejected():
    case = syn.make_case()
    def dup(i):
        for key in ("perception", "original_perception"):
            i[key]["upper"][1]["obs_id"] = "U01"
    ref, insp = rebuild(case, insp_mut=dup)
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "INVALID_INSPECTION_METADATA"
    ref, insp = rebuild(case, insp_mut=lambda i: i["perception"].__setitem__("upper", "nope"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "INVALID_INSPECTION_METADATA"


def test_error_perception_status_is_rejected():
    case = syn.make_case()
    ref, insp = rebuild(case, insp_mut=lambda i: [i[k].__setitem__("status", "ERROR") for k in ("perception", "original_perception")]
                        and i.__setitem__("processing_status", "ERROR"))
    assert error_code(ref, insp, case.reference_image, case.inspection_image) == "INVALID_INSPECTION_METADATA"


def test_metadata_parsing_is_strict():
    with pytest.raises(EvidenceError):
        load_metadata(b'{"a": NaN}', role="x", error_code="INVALID_INSPECTION_METADATA")
    with pytest.raises(EvidenceError):
        load_metadata(b"[1,2]", role="x", error_code="INVALID_INSPECTION_METADATA")
    with pytest.raises(EvidenceError):
        load_metadata(b"\xff\xfe", role="x", error_code="INVALID_INSPECTION_METADATA")


def test_paths_and_bytes_give_identical_results(tmp_path):
    case = syn.make_case()
    paths = []
    for name, data in zip(("r.json", "i.json", "r.png", "i.png"), case.args()):
        (tmp_path / name).write_bytes(data); paths.append(tmp_path / name)
    a = ENGINE.compare(*case.args()).substantive_dict()
    b = ENGINE.compare(*paths).substantive_dict()
    assert a == b


def test_load_image_rejects_bad_arrays():
    import numpy as np
    with pytest.raises(EvidenceError):
        load_image(np.zeros((10, 10, 3), np.float32), role="x")
    img = load_image(np.zeros((10, 12), np.uint8), role="x")
    assert (img.width, img.height) == (12, 10) and img.sha256 is None
