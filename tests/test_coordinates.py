import pytest

from inspection_engine.coordinates import ai_to_pixels, center, iou, pixels_to_ai, validate_ai_box


@pytest.mark.parametrize("w,h", [(900, 600), (600, 900), (1000, 1000), (1333, 517)])
def test_roundtrip_landscape_portrait(w, h):
    box_px = [round(w * 0.2), round(h * 0.1), round(w * 0.45), round(h * 0.7)]
    ai = pixels_to_ai(box_px, w, h)
    assert ai_to_pixels(ai, w, h) == box_px


def test_yx_order_not_confused():
    # ymin=100, xmin=500 on a 2000x1000 image -> x0=1000px, y0=100px
    assert ai_to_pixels([100, 500, 200, 600], 2000, 1000) == [1000, 100, 1200, 200]


def test_resized_mapping_uses_original_dimensions():
    # normalized coords from the sent (1/3 scaled) image map to the original pixels
    original = (3000, 1500)
    sent = (1000, 500)
    box_sent_px = [100, 50, 300, 250]
    ai = pixels_to_ai(box_sent_px, *sent)
    assert ai_to_pixels(ai, *original) == [300, 150, 900, 750]


def test_floor_ceil_never_shrinks():
    assert ai_to_pixels([0.4, 0.4, 999.6, 999.6], 7, 3) == [0, 0, 7, 3]
    tiny = ai_to_pixels([500, 500, 500.1, 500.1], 10, 10)
    assert tiny[2] > tiny[0] and tiny[3] > tiny[1]


def test_validate_box():
    assert validate_ai_box([10, 20, 30, 40])[0] == (10, 20, 30, 40)
    assert validate_ai_box(None)[1] == ["box_missing"]
    assert validate_ai_box([1, 2, 3])[1] == ["box_wrong_length"]
    assert validate_ai_box([1, "a", 3, 4])[1] == ["box_non_numeric"]
    assert validate_ai_box([1, True, 3, 4])[1] == ["box_non_numeric"]
    assert validate_ai_box([0, 0, 1200, 500])[1] == ["box_out_of_range"]
    assert validate_ai_box([30, 20, 10, 40])[1] == ["box_inverted_or_empty"]
    assert validate_ai_box([10, 20, 10, 40])[1] == ["box_inverted_or_empty"]
    box, flags = validate_ai_box([-3, 0, 1004, 500])
    assert box == (0, 0, 1000, 500) and flags == ["box_clamped"]
    assert validate_ai_box(["10", "20", "30", "40"])[0] == (10, 20, 30, 40)


def test_iou_and_center():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [10, 0, 20, 10]) == 0.0
    assert abs(iou([0, 0, 10, 10], [5, 0, 15, 10]) - 1 / 3) < 1e-9
    assert center([0, 0, 10, 20]) == (5.0, 10.0)
