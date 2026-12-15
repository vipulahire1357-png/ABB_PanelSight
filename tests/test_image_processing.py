import io

import numpy as np
import pytest
from PIL import Image

from inspection_engine.config import Settings
from inspection_engine.exceptions import ImageValidationError
from inspection_engine.image_processing import load_image, preprocess


def jpeg_bytes(img, **kw):
    buf = io.BytesIO()
    img.save(buf, "JPEG", **kw)
    return buf.getvalue()


@pytest.fixture
def s():
    return Settings()


def test_exif_orientation_corrected(s):
    img = Image.new("RGB", (400, 200), (10, 20, 30))
    img.paste((255, 0, 0), (0, 0, 50, 50))  # red marker top-left in stored pixels
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 CW on display
    loaded = load_image(jpeg_bytes(img, exif=exif, quality=95), settings=s)
    assert loaded.size == (200, 400)
    assert loaded.exif_orientation == 6
    assert any(t.startswith("exif_orientation_corrected") for t in loaded.transforms)
    arr = loaded.as_array()
    assert arr[10, 190, 0] > 200 and arr[10, 190, 1] < 60  # marker now top-right


def test_grayscale_and_transparent(s):
    gray = load_image(Image.new("L", (100, 80), 128), settings=s)
    assert gray.rgb.mode == "RGB" and gray.as_array()[0, 0].tolist() == [128, 128, 128]
    rgba = Image.new("RGBA", (100, 80), (0, 0, 0, 0))
    loaded = load_image(rgba, settings=s)
    assert loaded.as_array()[0, 0].tolist() == [255, 255, 255]  # composited on white
    assert any("alpha" in t for t in loaded.transforms)


def test_png_bytes_and_hash_of_source(s, tmp_path):
    import hashlib
    img = Image.new("RGB", (120, 90), (1, 2, 3))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    data = buf.getvalue()
    loaded = load_image(data, settings=s)
    assert loaded.sha256 == hashlib.sha256(data).hexdigest() and loaded.source_format == "PNG"


def test_numpy_requires_color_space(s):
    arr = np.zeros((60, 80, 3), np.uint8)
    arr[..., 2] = 255  # BGR red
    with pytest.raises(ImageValidationError):
        load_image(arr, settings=s)
    rgb = load_image(arr, settings=s, color_space="BGR").as_array()
    assert rgb[0, 0].tolist() == [255, 0, 0]
    rgb2 = load_image(arr, settings=s, color_space="RGB").as_array()
    assert rgb2[0, 0].tolist() == [0, 0, 255]
    gray = load_image(np.full((40, 40), 7, np.uint8), settings=s, color_space="GRAY").as_array()
    assert gray.shape == (40, 40, 3)


def test_rejects_empty_corrupt_small_large(tmp_path):
    s = Settings(max_pixels=1_000_000)
    with pytest.raises(ImageValidationError):
        load_image(b"", settings=s)
    with pytest.raises(ImageValidationError):
        load_image(b"not an image at all", settings=s)
    good = jpeg_bytes(Image.new("RGB", (300, 300), "white"))
    with pytest.raises(ImageValidationError):
        load_image(good[: len(good) // 3], settings=s)  # truncated
    with pytest.raises(ImageValidationError):
        load_image(Image.new("RGB", (10, 10)), settings=s)
    with pytest.raises(ImageValidationError):
        load_image(Image.new("RGB", (2000, 1000)), settings=s)
    p = tmp_path / "file.gif"
    p.write_bytes(b"GIF89a")
    with pytest.raises(ImageValidationError):
        load_image(p, settings=s)
    with pytest.raises(ImageValidationError):
        load_image(tmp_path / "missing.jpg", settings=s)


def test_file_size_limit(tmp_path):
    s = Settings(max_file_mb=0.001)
    p = tmp_path / "big.png"
    Image.fromarray(np.random.default_rng(0).integers(0, 255, (200, 200, 3), dtype=np.uint8)).save(p)
    with pytest.raises(ImageValidationError):
        load_image(p, settings=s)


def test_resize_preserves_aspect_and_no_upscale():
    s = Settings(max_long_side=1000)
    big = load_image(Image.new("RGB", (3000, 1500), "white"), settings=s)
    prep = preprocess(big, s)
    assert prep.sent_size == (1000, 500) and prep.original_size == (3000, 1500)
    assert abs(prep.scale_x - 1 / 3) < 1e-9 and abs(prep.scale_y - 1 / 3) < 1e-9
    assert Image.open(io.BytesIO(prep.data)).size == (1000, 500)
    small = load_image(Image.new("RGB", (600, 400), "white"), settings=s)
    assert preprocess(small, s).sent_size == (600, 400)


def test_original_unchanged_by_preprocess():
    s = Settings(max_long_side=256)
    src = Image.new("RGB", (800, 600), (50, 60, 70))
    before = src.tobytes()
    loaded = load_image(src, settings=s)
    preprocess(loaded, s)
    assert src.tobytes() == before and loaded.size == (800, 600)


def test_quality_warnings():
    s = Settings()
    dark = preprocess(load_image(Image.new("RGB", (400, 400), (5, 5, 5)), settings=s), s)
    assert "possibly_dark" in dark.quality.warnings and "possibly_blurry" in dark.quality.warnings
    bright = preprocess(load_image(Image.new("RGB", (400, 400), (255, 255, 255)), settings=s), s)
    assert "possibly_overexposed" in bright.quality.warnings
    rng = np.random.default_rng(1)
    sharp = Image.fromarray(rng.integers(0, 255, (400, 400, 3), dtype=np.uint8))
    assert "possibly_blurry" not in preprocess(load_image(sharp, settings=s), s).quality.warnings
