"""Coordinate transforms between original image, crop and normalized model space."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence


@dataclass(frozen=True)
class CropTransform:
    """sent_px = (orig_px - offset) * scale"""
    x0: int
    y0: int
    scale: float
    sent_w: int
    sent_h: int
    orig_w: int
    orig_h: int

    def to_crop(self, box: Sequence[float]) -> list[int]:
        x1, y1, x2, y2 = box
        s = self.scale
        return [round((x1 - self.x0) * s), round((y1 - self.y0) * s),
                round((x2 - self.x0) * s), round((y2 - self.y0) * s)]

    def to_original(self, box: Sequence[float]) -> list[int]:
        x1, y1, x2, y2 = box
        s = self.scale
        out = [round(x1 / s + self.x0), round(y1 / s + self.y0), round(x2 / s + self.x0), round(y2 / s + self.y0)]
        return clamp_box(out, self.orig_w, self.orig_h)


def clamp_box(box: Sequence[float], w: int, h: int) -> list[int]:
    x1, y1, x2, y2 = box
    x1, x2 = sorted((int(round(x1)), int(round(x2))))
    y1, y2 = sorted((int(round(y1)), int(round(y2))))
    return [max(0, min(w, x1)), max(0, min(h, y1)), max(0, min(w, x2)), max(0, min(h, y2))]


def norm1000_to_px(box: Sequence[float], w: int, h: int, order: str = "yx") -> Optional[list[int]]:
    """Gemini-style normalized box (0..1000, [ymin,xmin,ymax,xmax] when order='yx') -> pixel xyxy.
    Returns None for malformed or degenerate boxes (never fabricates)."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    try:
        v = [float(x) for x in box]
    except (TypeError, ValueError):
        return None
    if any(x < 0 or x > 1000 for x in v):
        return None
    if order == "yx":
        v = [v[1], v[0], v[3], v[2]]
    x1, x2 = sorted((v[0], v[2]))
    y1, y2 = sorted((v[1], v[3]))
    if x2 - x1 < 1 or y2 - y1 < 1:
        return None
    return clamp_box([x1 / 1000 * w, y1 / 1000 * h, x2 / 1000 * w, y2 / 1000 * h], w, h)


def px_to_norm1000(box: Sequence[float], w: int, h: int, order: str = "yx") -> list[int]:
    x1, y1, x2, y2 = box
    nx1, ny1, nx2, ny2 = (round(x1 * 1000 / w), round(y1 * 1000 / h), round(x2 * 1000 / w), round(y2 * 1000 / h))
    return [ny1, nx1, ny2, nx2] if order == "yx" else [nx1, ny1, nx2, ny2]


def area(b: Sequence[float]) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = area(a) + area(b) - inter
    return inter / union if union > 0 else 0.0


def center_inside(inner: Sequence[float], outer: Sequence[float]) -> bool:
    cx, cy = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]


def union_box(boxes: Sequence[Sequence[float]]) -> list[int]:
    return [int(min(b[0] for b in boxes)), int(min(b[1] for b in boxes)),
            int(max(b[2] for b in boxes)), int(max(b[3] for b in boxes))]
