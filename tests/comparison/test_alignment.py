"""Alignment hierarchy and validation (mandatory items 59-64)."""
import numpy as np
import pytest

from comparison_engine import ComparisonConfig, ComparisonEngine, ComparisonOptions, ComparisonStatus
from comparison_engine import synthetic as syn
from comparison_engine.alignment import _validate, level1, register
from tests.comparison.helpers import codes, compare

CFG = ComparisonConfig()


def test_level1_accepts_consistent_and_rejects_inconsistent_device_frames():
    assert level1([0, 0, 100, 50], [10, 10, 210, 110], True, True, CFG).accepted
    assert not level1([0, 0, 100, 50], [0, 0, 100, 100], True, True, CFG).accepted
    assert not level1([0, 0, 100, 50], None, True, False, CFG).accepted


@pytest.mark.parametrize("H,size", [(syn.T(35, -20), (900, 600)), (syn.S(1.4), (1260, 840)), (syn.R(4) @ syn.S(0.85), (900, 600))])
def test_59_60_61_registration_recovers_translation_scale_rotation(H, size):
    case = syn.make_case(transform=H, out_size=size)
    r = compare(case, alignment="registration")
    assert r.status == ComparisonStatus.PASS
    assert r.alignment.method in ("similarity", "homography") and r.alignment.level == 2
    T = np.array(r.alignment.transform_ref_to_inspection)
    # the recovered transform maps the reference device centre close to the true location
    c = np.array([450.0, 300.0, 1.0])
    got, true = T @ c, H @ c
    assert np.linalg.norm(got[:2] / got[2] - true[:2] / true[2]) < 4.0
    q = r.alignment.geometric_quality
    assert q["inliers"] >= CFG.min_inliers and q["reprojection_rms_rel"] <= CFG.max_reprojection_rel


def test_62_moderate_perspective_uses_validated_registration_and_passes():
    case = syn.make_case(transform=syn.P(0.001, 0.0003), out_size=(900, 600))
    r = compare(case)
    assert r.status == ComparisonStatus.PASS
    assert r.alignment.method == "homography"
    level1 = next(a for a in r.alignment.attempts if a["method"] == "device_relative")
    assert level1["accepted"] is False or level1.get("post_match_consistent") is False


def _pts():
    rng = np.random.default_rng(1)
    src = rng.uniform([260, 160], [640, 440], (80, 2)).astype(np.float32)
    return src


@pytest.mark.parametrize("H,reason", [
    (np.array([[0, 0, 0], [0, 0, 0], [0, 0, 1.0]]), "degenerate"),
    (np.array([[-1, 0, 900], [0, 1, 0], [0, 0, 1.0]]), "reflecting"),
    (np.array([[1, 0, 0], [0, 1, 0], [0.004, 0, 1.0]]), None),
    (np.array([[3.0, 0, 0], [0, 0.5, 0], [0, 0, 1.0]]), "anisotropic"),
])
def test_63_degenerate_and_implausible_transforms_are_rejected(H, reason):
    src = _pts()
    hom = np.hstack([src, np.ones((len(src), 1), np.float32)]) @ H.T
    with np.errstate(all="ignore"):
        dst = (hom[:, :2] / np.where(np.abs(hom[:, 2:3]) < 1e-9, 1e-9, hom[:, 2:3])).astype(np.float32)
    ok, quality, reasons = _validate("homography", H, src, dst, np.ones(len(src), bool), syn.DEVICE, (600, 900, 3), 500.0, CFG)
    assert not ok
    if reason:
        assert any(reason in r for r in reasons)


def test_64_mirrored_image_is_never_aligned_and_never_passes():
    case = syn.make_case(image_edit=lambda im: np.ascontiguousarray(im[:, ::-1]))
    forced = compare(case, alignment="registration")
    assert forced.status == ComparisonStatus.INCOMPLETE and "COMPARISON_INCONCLUSIVE" in [i.diagnostics.get("diagnostic_code", i.code) for i in forced.incomplete_issues]
    assert forced.alignment.accepted is False
    # mirrored metadata (labels reversed left-to-right) under device-relative alignment must FAIL
    mirrored = syn.make_case(insp_spec=syn.Spec(upper=list(reversed(syn.default_spec().upper)), lower=list(reversed(syn.default_spec().lower))))
    assert compare(mirrored).status == ComparisonStatus.FAIL


def test_registration_without_texture_is_rejected():
    case = syn.make_case(transform=syn.T(10, 10), out_size=(900, 600))
    flat = np.full((600, 900, 3), 200, np.uint8)
    reg = register(flat, flat, syn.DEVICE, [], None, CFG)
    assert not reg.accepted and reg.level == 3


def test_registration_is_deterministic():
    case = syn.make_case(transform=syn.R(3) @ syn.S(1.1), out_size=(1000, 700))
    a = compare(case, alignment="registration").alignment
    b = compare(case, alignment="registration").alignment
    assert a.transform_ref_to_inspection == b.transform_ref_to_inspection
