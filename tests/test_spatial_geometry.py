"""Phase 2 device-relative geometry, regions and configuration. Offline."""
import math

import numpy as np
import pytest

from spatial_engine.config import DeviceGeometryProfile, OrientationConfig, SpatialConfig, load_spatial_config
from spatial_engine.exceptions import SpatialConfigError, SpatialInputError
from spatial_engine.geometry import DeviceFrame, compute_features, measure_orientation, row_costs
from spatial_engine.engine import analyze_spatial

from .spatial_helpers import dev, perception, three_terminal_groups


def test_normalization_preserves_outside_coordinates():
    f = DeviceFrame.from_box([100, 300, 200, 600])
    assert f.to_rel_point(150, 300) == (0.5, 0.0)
    u, v = f.to_rel_point(150, 240)
    assert u == 0.5 and v == pytest.approx(-0.2)
    assert f.to_rel_point(260, 900) == (1.6, 2.0)
    assert f.to_rel_box([120, 230, 180, 290]) == pytest.approx([0.2, -0.233333, 0.8, -0.033333], abs=1e-6)


def test_frame_round_trip_with_rotation():
    f = DeviceFrame.from_box([200, 150, 400, 450], 7.5, "supplied")
    for u, v in ((0.3, -0.2), (1.2, 1.4), (0.0, 0.0)):
        assert f.to_rel_point(*f.from_rel_point(u, v)) == pytest.approx((u, v), abs=1e-9)
    assert f.transform().method == "rotation_about_box_centre"
    assert DeviceFrame.from_box([0, 0, 10, 10]).transform().method == "axis_aligned_bbox"


@pytest.mark.parametrize("box", [[10, 10, 10, 20], [10, 20, 30, 5], [0, 0, float("nan"), 3]])
def test_frame_rejects_degenerate_boxes(box):
    with pytest.raises(ValueError):
        DeviceFrame.from_box(box)


def test_features_and_gates():
    p = DeviceGeometryProfile()
    f = DeviceFrame.from_box([100, 300, 200, 600])
    feat = compute_features(f, [120, 230, 180, 290], p)
    assert feat.row_side == "upper" and feat.horizontal_overlap == 1 and feat.horizontal_displacement == 0
    comps, reasons = row_costs(feat, "upper", p)
    assert reasons == [] and comps["horizontal"] == 0 and comps["row"] == 0
    assert row_costs(feat, "lower", p) == (None, ["ROW_SIDE_GATE"])
    far = compute_features(f, [300, 230, 340, 290], p)
    assert "HORIZONTAL_GATE" in row_costs(far, "upper", p)[1]
    high = compute_features(DeviceFrame.from_box([100, 500, 200, 700]), [120, 0, 180, 40], p)
    assert "VERTICAL_GATE" in row_costs(high, "upper", p)[1]
    mid = compute_features(f, [120, 430, 180, 470], p)
    assert mid.row_side == "ambiguous"
    up, lo = row_costs(mid, "upper", p)[0], row_costs(mid, "lower", p)[0]
    assert up["row"] == lo["row"] == pytest.approx(0.5)


def test_device_regions_and_boundary_zones_adapt_to_neighbours():
    ev = analyze_spatial(three_terminal_groups())
    zones = {tuple(z.device_obs_ids): z for z in ev.boundary_zones}
    assert set(zones) == {("D01", "D02"), ("D02", "D03")}
    # Half-width = 0.1 * min(device widths) = 10 px around the shared edge at x=200.
    assert zones[("D01", "D02")].box_px[0] == 190 and zones[("D01", "D02")].box_px[2] == 210
    f = {fr.device_obs_id: fr for fr in ev.frames}
    assert f["D02"].neighbours == ["D01", "D03"]
    r = f["D01"].regions
    assert r.body.box_rel == [0, 0, 1, 1] and r.upper.box_rel[1] == -1.0 and r.label is not None
    # Regions of adjacent devices overlap deliberately (competition, not nearest assignment).
    assert r.upper.box_px[2] > f["D02"].box_px[0]


def test_supplied_orientation_is_used_and_recorded():
    angle = 8.0
    frame = DeviceFrame.from_box([400, 300, 600, 600], angle)
    x, y = frame.from_rel_point(0.9, -0.15)
    box = [int(x) - 15, int(y) - 20, int(x) + 15, int(y) + 20]
    p = perception(dev([400, 300, 600, 600], "X1", upper=[("a", box)]))
    plain = analyze_spatial(p).associations[0]
    rotated = analyze_spatial(p, orientations={"D01": angle})
    a = rotated.associations[0]
    assert rotated.frames[0].transform.method == "rotation_about_box_centre"
    assert rotated.frames[0].transform.angle_source == "supplied"
    assert a.relative.u == pytest.approx(0.9, abs=0.01) and a.relative.v == pytest.approx(-0.15, abs=0.01)
    assert abs(plain.relative.u - 0.9) > 0.05
    with pytest.raises(SpatialInputError):
        analyze_spatial(p, orientations={"D99": 1.0})
    with pytest.raises(SpatialInputError):
        analyze_spatial(p, orientations={"D01": 60.0})


def _rotated_device_image(angle):
    import cv2
    img = np.full((600, 600, 3), 235, np.uint8)
    t = math.radians(angle)

    def rot(x, y):
        dx, dy = x - 300, y - 300
        return 300 + dx * math.cos(t) - dy * math.sin(t), 300 + dx * math.sin(t) + dy * math.cos(t)

    body = [rot(200, 150), rot(400, 150), rot(400, 450), rot(200, 450)]
    cv2.fillPoly(img, [np.array(body, np.int32)], (90, 90, 100))
    for x in range(220, 400, 30):
        a, b = rot(x, 160), rot(x, 440)
        cv2.line(img, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), (220, 220, 220), 3)
    xs, ys = [p[0] for p in body], [p[1] for p in body]
    return img, [int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1]


@pytest.mark.parametrize("angle", [0.0, 4.0, -6.0])
def test_optional_opencv_orientation_estimate(angle):
    img, box = _rotated_device_image(angle)
    m = measure_orientation(img, box, OrientationConfig(enabled=True))
    assert m["reliable"]
    assert m["angle_deg"] == pytest.approx(angle, abs=0.5)


def test_orientation_estimate_refuses_featureless_crop():
    img = np.full((300, 300, 3), 200, np.uint8)
    m = measure_orientation(img, [50, 50, 250, 250], OrientationConfig(enabled=True))
    assert not m["reliable"] and m["angle_deg"] == 0.0


def test_orientation_disabled_by_default_and_applied_when_enabled():
    from spatial_engine.images import rgb_sha256
    img, box = _rotated_device_image(5.0)
    p = perception(dev(box, "X1", upper=[("a", [280, 60, 320, 120])]), width=600, height=600)
    p.image.sha256 = rgb_sha256(img)
    assert analyze_spatial(p, image=img).frames[0].transform.method == "axis_aligned_bbox"
    cfg = SpatialConfig(orientation=OrientationConfig(enabled=True))
    fr = analyze_spatial(p, cfg, image=img).frames[0]
    assert fr.transform.angle_source == "opencv_line_estimate"
    assert fr.transform.angle_deg == pytest.approx(5.0, abs=0.5)


def test_config_validation_and_hash():
    assert SpatialConfig().sha256() == load_spatial_config({}).sha256()
    with pytest.raises(SpatialConfigError):
        load_spatial_config({"weights": {"horizontal": -1}})
    with pytest.raises(SpatialConfigError):
        load_spatial_config({"decision": {"max_accept_cost": 2.0, "max_accept_cost_corroborated": 1.0}})
    with pytest.raises(SpatialConfigError):
        load_spatial_config({"profiles": {"relay": {}}})
    with pytest.raises(SpatialConfigError):
        load_spatial_config({"default_profile": {"row_split": 0.05, "row_ambiguity_band": 0.1}})
    with pytest.raises(SpatialConfigError):
        load_spatial_config({"unknown": 1})
    custom = load_spatial_config({"weights": {"horizontal": 2.0}})
    assert custom.sha256() != SpatialConfig().sha256()
    assert custom.profile_for("fuse").max_horizontal_outside == 0.4
    assert custom.profile_for("other") == custom.default_profile
