"""Box validation and device-relative coordinate frames.

Canonical boxes are [x_min, y_min, x_max, y_max] integer pixels, half-open, in the
orientation-corrected canonical crop. Provider [y, x, y, x] 0-1000 boxes are never used here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

Box = Sequence[float]


def box_problem(box, width: int, height: int) -> str | None:
    """Return None when the box is a valid canonical box inside the image, else a reason."""
    if box is None:
        return "box_missing"
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return "box_wrong_length"
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in box):
        return "box_non_numeric"
    x0, y0, x1, y1 = box
    if x0 >= x1 or y0 >= y1:
        return "box_inverted_or_empty"
    if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
        return "box_outside_image"
    if (x1 - x0) < 2 or (y1 - y0) < 2:
        return "box_too_small"
    return None


def center(box: Box) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)


def iou(a: Box, b: Box) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def inside_fraction(box: Box, width: int, height: int) -> float:
    area = max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])
    if area <= 0:
        return 0.0
    ix = max(0.0, min(box[2], width) - max(box[0], 0))
    iy = max(0.0, min(box[3], height) - max(box[1], 0))
    return ix * iy / area


def clip_box(box: Box, width: int, height: int) -> tuple[list[int] | None, bool]:
    """Integer half-open box clipped to the image; never grows. Returns (box|None, clipped)."""
    x0, y0 = int(math.floor(box[0])), int(math.floor(box[1]))
    x1, y1 = int(math.ceil(box[2])), int(math.ceil(box[3]))
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
    if cx0 >= cx1 or cy0 >= cy1:
        return None, True
    return [cx0, cy0, cx1, cy1], (cx0, cy0, cx1, cy1) != (x0, y0, x1, y1)


@dataclass(frozen=True)
class Frame:
    """Axis-aligned device frame: maps pixels to device-relative (u, v) and back.

    u = (x - x0) / w, v = (y - y0) / h. Values outside [0, 1] are legitimate (ferrules
    above/below or beside the device body) and are never clamped.
    """
    x0: float
    y0: float
    w: float
    h: float

    @classmethod
    def from_box(cls, box: Box) -> "Frame":
        return cls(float(box[0]), float(box[1]), float(box[2] - box[0]), float(box[3] - box[1]))

    def to_rel(self, box: Box) -> tuple[float, float, float, float]:
        cx, cy = center(box)
        return ((cx - self.x0) / self.w, (cy - self.y0) / self.h,
                (box[2] - box[0]) / self.w, (box[3] - box[1]) / self.h)

    def from_rel(self, u: float, v: float, wn: float, hn: float) -> list[float]:
        cx, cy = self.x0 + u * self.w, self.y0 + v * self.h
        half_w, half_h = wn * self.w / 2.0, hn * self.h / 2.0
        return [cx - half_w, cy - half_h, cx + half_w, cy + half_h]

    @property
    def aspect(self) -> float:
        return self.w / self.h


def project_box(H: np.ndarray, box: Box) -> list[float]:
    """Project a box's four corners through a 3x3 transform; return the axis-aligned bound."""
    pts = np.array([[box[0], box[1], 1.0], [box[2], box[1], 1.0], [box[2], box[3], 1.0], [box[0], box[3], 1.0]]).T
    proj = H @ pts
    if np.any(np.abs(proj[2]) < 1e-9):
        raise ValueError("Degenerate projection")
    xs, ys = proj[0] / proj[2], proj[1] / proj[2]
    return [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]
