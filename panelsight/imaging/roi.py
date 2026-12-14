"""Tight ROI cropping with padding, boundary protection and traceable transforms."""
from __future__ import annotations

from typing import Sequence

import cv2
import numpy as np

from .coordinates import CropTransform, clamp_box


class InvalidRoiError(ValueError):
    pass


MIN_ROI_SIDE = 8


def validate_bbox(bbox: Sequence[float], width: int, height: int) -> list[int]:
    if len(bbox) != 4:
        raise InvalidRoiError(f"bbox must have 4 values, got {bbox}")
    b = clamp_box(bbox, width, height)
    if b[2] - b[0] < MIN_ROI_SIDE or b[3] - b[1] < MIN_ROI_SIDE:
        raise InvalidRoiError(f"ROI {list(bbox)} is empty or smaller than {MIN_ROI_SIDE}px after clamping to image")
    return b


def pad_bbox(bbox: Sequence[int], pad: int, width: int, height: int) -> list[int]:
    x1, y1, x2, y2 = bbox
    return clamp_box([x1 - pad, y1 - pad, x2 + pad, y2 + pad], width, height)


def crop_with_transform(rgb: np.ndarray, bbox: Sequence[int], padding: int, max_long_side: int):
    """Return (crop_rgb, padded_bbox, transform). Original array is never modified.
    Downscales only if the crop exceeds max_long_side (aspect ratio preserved, INTER_AREA)."""
    h, w = rgb.shape[:2]
    b = validate_bbox(bbox, w, h)
    pb = pad_bbox(b, padding, w, h)
    crop = rgb[pb[1]:pb[3], pb[0]:pb[2]].copy()
    if crop.size == 0:
        raise InvalidRoiError(f"Empty crop for {bbox}")
    ch, cw = crop.shape[:2]
    scale = 1.0
    if max(ch, cw) > max_long_side:
        scale = max_long_side / max(ch, cw)
        crop = cv2.resize(crop, (max(1, round(cw * scale)), max(1, round(ch * scale))), interpolation=cv2.INTER_AREA)
    t = CropTransform(x0=pb[0], y0=pb[1], scale=scale, sent_w=crop.shape[1], sent_h=crop.shape[0], orig_w=w, orig_h=h)
    return crop, pb, t
