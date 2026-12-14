import io

import numpy as np
import pytest
from PIL import Image

from panelsight.imaging.coordinates import CropTransform, iou, norm1000_to_px, px_to_norm1000
from panelsight.imaging.preprocessing import ImageLoadError, encode_image, load_image
from panelsight.imaging.quality import assess_quality
from panelsight.imaging.roi import InvalidRoiError, crop_with_transform, pad_bbox, validate_bbox


def _png(tmp_path, arr, name="a.png"):
    p = tmp_path / name
    Image.fromarray(arr).save(p)
    return p


def test_load_valid_image_and_hash(tmp_path):
    arr = np.random.default_rng(0).integers(0, 255, (60, 80, 3), dtype=np.uint8)
    li = load_image(_png(tmp_path, arr), "image_001")
    assert li.width == 80 and li.height == 60 and len(li.sha256) == 64
    assert np.array_equal(li.rgb, arr)


def test_exif_orientation_applied(tmp_path):
    im = Image.new("RGB", (40, 20), "white")
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90
    p = tmp_path / "r.jpg"
    im.save(p, exif=exif)
    li = load_image(p, "x")
    assert (li.width, li.height) == (20, 40)


def test_rejects_bad_inputs(tmp_path):
    (tmp_path / "x.txt").write_text("hi")
    with pytest.raises(ImageLoadError, match="unsupported"):
        load_image(tmp_path / "x.txt", "x")
    (tmp_path / "bad.png").write_bytes(b"\x89PNG\r\n\x1a\nnot really")
    with pytest.raises(ImageLoadError, match="unreadable"):
        load_image(tmp_path / "bad.png", "x")
    (tmp_path / "empty.png").write_bytes(b"")
    with pytest.raises(ImageLoadError, match="empty"):
        load_image(tmp_path / "empty.png", "x")


def test_pixel_limit_decompression_protection(tmp_path):
    p = _png(tmp_path, np.zeros((300, 300, 3), np.uint8))
    with pytest.raises(ImageLoadError):
        load_image(p, "x", max_pixels=10_000)


def test_file_size_limit(tmp_path):
    p = _png(tmp_path, np.random.default_rng(1).integers(0, 255, (400, 400, 3), dtype=np.uint8))
    with pytest.raises(ImageLoadError, match="MB"):
        load_image(p, "x", max_file_mb=0.01)


def test_crop_padding_boundaries_and_transform():
    rgb = np.zeros((100, 200, 3), np.uint8)
    crop, pbox, tf = crop_with_transform(rgb, [5, 5, 50, 40], 10, 4096)
    assert pbox == [0, 0, 60, 50] and crop.shape[:2] == (50, 60)
    assert tf.to_original(tf.to_crop([20, 20, 30, 30])) == [20, 20, 30, 30]
    assert pad_bbox([190, 90, 200, 100], 20, 200, 100) == [170, 70, 200, 100]


def test_multiple_rois_independent():
    rgb = np.arange(100 * 100 * 3, dtype=np.uint8).reshape(100, 100, 3)
    original = rgb.copy()
    a, pa, _ = crop_with_transform(rgb, [0, 0, 30, 30], 0, 4096)
    b, pb, _ = crop_with_transform(rgb, [50, 50, 90, 80], 0, 4096)
    assert a.shape[:2] == (30, 30) and b.shape[:2] == (30, 40)
    a[:] = 0
    assert np.array_equal(rgb, original)  # originals preserved


def test_invalid_and_empty_roi():
    with pytest.raises(InvalidRoiError):
        validate_bbox([10, 10, 12, 12], 100, 100)
    with pytest.raises(InvalidRoiError):
        validate_bbox([200, 200, 300, 300], 100, 100)
    with pytest.raises(InvalidRoiError):
        validate_bbox([1, 2, 3], 100, 100)


def test_downscale_only_when_needed_preserves_aspect():
    rgb = np.zeros((1000, 3000, 3), np.uint8)
    crop, _, tf = crop_with_transform(rgb, [0, 0, 3000, 1000], 0, 1500)
    assert crop.shape[:2] == (500, 1500) and tf.scale == 0.5
    assert tf.to_original([100, 100, 200, 200]) == [200, 200, 400, 400]
    crop2, _, tf2 = crop_with_transform(rgb, [0, 0, 300, 100], 0, 1500)
    assert tf2.scale == 1.0 and crop2.shape[:2] == (100, 300)


def test_norm1000_conversion_yx():
    assert norm1000_to_px([100, 200, 500, 600], 1000, 2000, "yx") == [200, 200, 600, 1000]
    assert norm1000_to_px([0, 0, 0, 0], 100, 100) is None
    assert norm1000_to_px([0, 0, 1200, 10], 100, 100) is None
    assert norm1000_to_px("bad", 100, 100) is None
    b = [10, 20, 50, 80]
    assert norm1000_to_px(px_to_norm1000(b, 200, 100), 200, 100) == b
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0 and iou([0, 0, 1, 1], [5, 5, 6, 6]) == 0.0


def test_quality_detection():
    flat = np.full((500, 500, 3), 128, np.uint8)
    assert any(w.startswith("BLUR") for w in assess_quality(flat).warnings)
    glare = np.random.default_rng(0).integers(0, 255, (500, 500, 3), dtype=np.uint8)
    glare[:200] = 255
    assert any(w.startswith("GLARE") for w in assess_quality(glare).warnings)
    dark = np.random.default_rng(0).integers(0, 30, (500, 500, 3), dtype=np.uint8)
    assert any(w.startswith("UNDEREXPOSED") for w in assess_quality(dark).warnings)
    assert any(w.startswith("LOW_RESOLUTION") for w in assess_quality(glare[:100, :100]).warnings)


def test_png_encoding_is_lossless_and_jpeg_configurable():
    arr = np.random.default_rng(3).integers(0, 255, (40, 50, 3), dtype=np.uint8)
    data, mime = encode_image(arr, "png")
    assert mime == "image/png" and np.array_equal(np.array(Image.open(io.BytesIO(data))), arr)
    lo, _ = encode_image(arr, "jpeg", 50)
    hi, m2 = encode_image(arr, "jpeg", 98)
    assert m2 == "image/jpeg" and len(hi) > len(lo)
