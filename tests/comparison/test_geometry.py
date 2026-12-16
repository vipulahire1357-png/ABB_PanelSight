import numpy as np
import pytest

from comparison_engine.geometry import Frame, box_problem, clip_box, inside_fraction, iou, project_box


def test_box_problem_rejects_malformed_and_out_of_bounds():
    assert box_problem([0, 0, 10, 10], 20, 20) is None
    assert box_problem(None, 20, 20) == "box_missing"
    assert box_problem([0, 0, 10], 20, 20) == "box_wrong_length"
    assert box_problem([0, 0, float("nan"), 10], 20, 20) == "box_non_numeric"
    assert box_problem([10, 0, 5, 10], 20, 20) == "box_inverted_or_empty"
    assert box_problem([0, 0, 21, 10], 20, 20) == "box_outside_image"
    assert box_problem([True, 0, 5, 5], 20, 20) == "box_non_numeric"


@pytest.mark.parametrize("dx,dy,s", [(0, 0, 1), (37, -12, 1), (0, 0, 2.5), (100, 40, 0.4)])
def test_device_relative_coordinates_are_translation_and_scale_invariant(dx, dy, s):
    device, ferrule = [100, 200, 500, 400], [150, 120, 190, 190]
    t = lambda b: [b[0] * s + dx, b[1] * s + dy, b[2] * s + dx, b[3] * s + dy]
    a = Frame.from_box(device).to_rel(ferrule)
    b = Frame.from_box(t(device)).to_rel(t(ferrule))
    assert np.allclose(a, b)


def test_relative_coordinates_outside_device_are_not_clamped():
    u, v, _, _ = Frame.from_box([100, 100, 200, 200]).to_rel([0, 0, 20, 20])
    assert u < 0 and v < 0


def test_clip_box_never_grows_and_reports_clipping():
    assert clip_box([-5.2, 3.0, 12.7, 9.0], 10, 10) == ([0, 3, 10, 9], True)
    assert clip_box([20, 20, 30, 30], 10, 10) == (None, True)
    assert clip_box([1, 1, 5, 5], 10, 10) == ([1, 1, 5, 5], False)


def test_iou_inside_fraction_and_projection():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [10, 10, 20, 20]) == 0.0
    assert inside_fraction([-10, 0, 10, 10], 100, 100) == pytest.approx(0.5)
    H = np.array([[2, 0, 5], [0, 2, 7], [0, 0, 1]], float)
    assert project_box(H, [0, 0, 10, 10]) == [5, 7, 25, 27]
