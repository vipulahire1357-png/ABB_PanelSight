import cv2
import numpy as np
import pytest

from inspection_engine.annotation import (COLOR_UNRESOLVED, COLOR_DEVICE, COLOR_DEVICE_ID, COLOR_OK, annotate,
                                          annotate_from_files, ascii_label)
from inspection_engine.config import Settings
from inspection_engine.schemas import ImageInfo, PerceptionResult, ProcessingStatus, ProviderInfo
from inspection_engine.sorting import sort_and_number
from inspection_engine.validation import apply_extraction, assess, build_extraction

from .conftest import SYN_DEVICE, SYN_H, SYN_UPPER, SYN_W, make_synthetic_image, synthetic_response


def build(data=None):
    s = Settings()
    r = PerceptionResult(inspection_id="i", timestamp="t", status=ProcessingStatus.ERROR,
                         provider=ProviderInfo(model="m", endpoint_path="/p", prompt_version="v"),
                         image=ImageInfo(name="syn.png", sha256="0", original_width=SYN_W, original_height=SYN_H))
    apply_extraction(r, build_extraction(data or synthetic_response(), SYN_W, SYN_H, s))
    sort_and_number(r)
    assess(r, s)
    return r


def test_boxes_drawn_at_exact_pixels_and_original_untouched():
    img = make_synthetic_image()
    before = img.copy()
    out = annotate(img, build())
    assert np.array_equal(img, before)  # original preserved
    assert out.shape == (SYN_H, SYN_W, 3)
    x0, y0, x1, y1 = SYN_DEVICE
    assert tuple(out[(y0 + y1) // 2, x0]) == COLOR_DEVICE  # left edge of device box
    assert tuple(out[(y0 + y1) // 2, x1 - 1]) == COLOR_DEVICE  # half-open right edge
    ux0, uy0, ux1, uy1 = SYN_UPPER["-BAR1-L1"]
    assert tuple(out[(uy0 + uy1) // 2, ux0]) == COLOR_OK


def test_unreadable_drawn_neutral():
    data = synthetic_response()
    data["upper"][0] = {"id": None, "box": data["upper"][0]["box"], "status": "unreadable"}  # rightmost (L3)
    out = annotate(make_synthetic_image(), build(data))
    x0, y0, x1, y1 = SYN_UPPER["-BAR1-L3"]
    column = out[y0:y1, x0]
    assert any(tuple(p) == COLOR_UNRESOLVED for p in column)


def test_labels_match_metadata_ids():
    r = build()
    assert [o.obs_id for o in r.upper] == ["U01", "U02", "U03"]
    assert ascii_label("-BAR1\u2013L1") == "-BAR1?L1"


def test_size_mismatch_rejected():
    with pytest.raises(ValueError):
        annotate(np.zeros((10, 10, 3), np.uint8), build())


def test_regenerate_from_files(tmp_path):
    img = make_synthetic_image()
    p = tmp_path / "syn.png"
    cv2.imwrite(str(p), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    m = tmp_path / "metadata.json"
    m.write_text(build().model_dump_json())
    out, warnings = annotate_from_files(p, m, Settings())
    assert np.array_equal(out, annotate(img, build()))
    assert warnings and "hash" in warnings[0]


def test_deterministic_rendering():
    a = annotate(make_synthetic_image(), build())
    b = annotate(make_synthetic_image(), build())
    assert np.array_equal(a, b)
