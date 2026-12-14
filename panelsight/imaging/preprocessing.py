"""Safe image loading and encoding."""
from __future__ import annotations

import io
import warnings
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from ..utils.fsutil import sha256_bytes

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


class ImageLoadError(ValueError):
    pass


@dataclass
class LoadedImage:
    image_id: str
    path: Path
    file_name: str
    sha256: str
    rgb: np.ndarray  # HxWx3 uint8, RGB, EXIF-orientation applied

    @property
    def width(self) -> int:
        return int(self.rgb.shape[1])

    @property
    def height(self) -> int:
        return int(self.rgb.shape[0])


def load_image(path: Path, image_id: str, max_file_mb: float = 40.0, max_pixels: int = 60_000_000) -> LoadedImage:
    path = Path(path)
    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ImageLoadError(f"{path.name}: unsupported file type {path.suffix}")
    if not path.is_file():
        raise ImageLoadError(f"{path.name}: file not found")
    size = path.stat().st_size
    if size == 0:
        raise ImageLoadError(f"{path.name}: empty file")
    if size > max_file_mb * 1024 * 1024:
        raise ImageLoadError(f"{path.name}: file exceeds {max_file_mb} MB limit")
    data = path.read_bytes()
    digest = sha256_bytes(data)
    old_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                w, h = probe.size
                if w * h > max_pixels:
                    raise ImageLoadError(f"{path.name}: {w}x{h} exceeds pixel limit {max_pixels}")
                probe.verify()
            with Image.open(io.BytesIO(data)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                rgb = np.array(im, dtype=np.uint8)
    except ImageLoadError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageLoadError(f"{path.name}: rejected as decompression bomb ({exc})") from None
    except Exception as exc:  # corrupt / truncated
        raise ImageLoadError(f"{path.name}: unreadable image ({type(exc).__name__}: {exc})") from None
    finally:
        Image.MAX_IMAGE_PIXELS = old_limit
    return LoadedImage(image_id=image_id, path=path, file_name=path.name, sha256=digest, rgb=rgb)


def encode_image(rgb: np.ndarray, fmt: str = "png", jpeg_quality: int = 92) -> tuple[bytes, str]:
    """Encode RGB array. PNG is lossless (preserves small print); JPEG uses configurable quality."""
    if rgb.size == 0:
        raise ValueError("Cannot encode empty image")
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    if fmt == "jpeg":
        ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, int(jpeg_quality)])
        mime = "image/jpeg"
    else:
        ok, buf = cv2.imencode(".png", bgr, [cv2.IMWRITE_PNG_COMPRESSION, 3])
        mime = "image/png"
    if not ok:
        raise ValueError("Image encoding failed")
    return buf.tobytes(), mime


def save_rgb(path: Path, rgb: np.ndarray, jpeg_quality: int = 92) -> None:
    from ..utils.fsutil import atomic_write_bytes
    fmt = "jpeg" if Path(path).suffix.lower() in (".jpg", ".jpeg") else "png"
    data, _ = encode_image(rgb, fmt, jpeg_quality)
    atomic_write_bytes(Path(path), data)
