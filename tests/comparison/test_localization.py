"""Defect localization (mandatory items 65-67)."""
import numpy as np

from comparison_engine import ComparisonConfig
from comparison_engine import synthetic as syn
from comparison_engine.geometry import iou
from comparison_engine.localization import draw
from tests.comparison.helpers import compare, position, variant


def test_65_missing_ferrule_gets_dashed_projected_expected_box():
    H, size = syn.T(30, 20) @ syn.S(1.2), (1150, 780)
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, None)), transform=H, out_size=size))
    item = next(i for i in r.localization if i.image_role == "inspection")
    assert (item.geometry_source, item.line_style, item.color_role, item.code) == ("projected_expected", "dashed", "review", "SUSPECTED_MISSING_FERRULE")
    truth = syn.to_px(syn.project(H, syn.slot_box("upper", 1, 4)), *size)
    assert iou(item.box_px, truth) > 0.8
    assert position(r, "upper", 2).projected_expected_box_px == item.box_px


def test_65b_projection_through_registration():
    H = syn.R(3) @ syn.S(0.9)
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(2, None)), transform=H, out_size=(900, 600)),
                alignment="registration")
    item = next(i for i in r.localization if i.image_role == "inspection")
    truth = syn.to_px(syn.project(H, syn.slot_box("upper", 2, 4)), 900, 600)
    assert item.geometry_source == "projected_expected" and iou(item.box_px, truth) > 0.6


def test_66_unreliable_alignment_never_fabricates_projected_boxes():
    def fn(perc):
        perc["device"].update(box_px=None, box_ai=None, box_valid=False)
    r = compare(syn.make_case(insp_spec=variant(lambda s: s.upper.__setitem__(1, None)), insp_edit=fn, insp_original_edit=fn),
                config=ComparisonConfig(registration_enabled=False))
    p = position(r, "upper", 2)
    assert p.status == "SUSPECTED_MISSING_FERRULE" and p.projected_expected_box_px is None
    issue = next(i for i in r.review_issues if i.code == "SUSPECTED_MISSING_FERRULE")
    assert issue.localization_unavailable_reason
    assert not any(i.geometry_source == "projected_expected" for i in r.localization)


def test_67_all_boxes_within_image_bounds_and_drawable():
    def fn(s):
        s.upper[0], s.upper[1] = s.upper[1], s.upper[0]; s.lower[2] = None; s.device_id = "BAR7"
    case = syn.make_case(insp_spec=variant(fn), transform=syn.T(-150, -20), out_size=(700, 590))
    r = compare(case)
    assert r.localization
    for item in r.localization:
        w, h = (700, 590) if item.image_role == "inspection" else (900, 600)
        x0, y0, x1, y1 = item.box_px
        assert 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h
    swap = [i for i in r.localization if i.code == "SWAPPED_FERRULES" and i.image_role == "inspection"]
    assert len(swap) == 2 and all(i.line_style == "solid" and i.color_role == "defect" for i in swap)
    out = draw(case.insp_rgb, r.localization)
    assert out.shape == case.insp_rgb.shape and not np.array_equal(out[:, :, ::-1], case.insp_rgb)


def test_review_items_are_yellow_role():
    r = compare(syn.make_case(insp_edit=lambda p: p["upper"][0].update(text=None, status="unreadable"),
                              insp_original_edit=lambda p: p["upper"][0].update(text=None, status="unreadable")))
    item = next(i for i in r.localization if i.image_role == "inspection")
    assert item.color_role == "review" and item.geometry_source == "observed"
