"""Geometric candidate proposal using OpenCV.

These are PROPOSALS only. They are shown to the operator for confirmation/correction,
and every detection is traceable to its source ("opencv", "vision", "manual").
Heuristics are tuned for light label sleeves (ferrules) against darker backgrounds and
must be validated on real plant images before relying on automatic proposals.
"""
from __future__ import annotations

from typing import Optional, Protocol, Sequence

import cv2
import numpy as np

from ..imaging.coordinates import clamp_box, iou, union_box


class LocalDetector(Protocol):
    """Extension point for future local detectors (e.g. YOLO, PaddleOCR).
    No implementation or weights are bundled; see docs/ARCHITECTURE.md (Future extensions)."""

    def propose(self, rgb: np.ndarray, region: Sequence[int]) -> list[dict]: ...


def _nms(boxes: list[list[int]], thr: float = 0.3) -> list[list[int]]:
    boxes = sorted(boxes, key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
    keep: list[list[int]] = []
    for b in boxes:
        if all(iou(b, k) < thr for k in keep):
            keep.append(b)
    return keep


def propose_label_boxes(rgb: np.ndarray, region: Optional[Sequence[int]] = None,
                        min_area: int = 300, max_area_frac: float = 0.25,
                        min_aspect: float = 1.3, max_aspect: float = 9.0, min_fill: float = 0.65) -> list[list[int]]:
    """Find bright, roughly rectangular label-like regions inside `region` (original px)."""
    h, w = rgb.shape[:2]
    rx1, ry1, rx2, ry2 = clamp_box(region or [0, 0, w, h], w, h)
    sub = rgb[ry1:ry2, rx1:rx2]
    if sub.size == 0:
        return []
    gray = cv2.cvtColor(sub, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    t1, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Multi-level Otsu: if the bright class is too large (e.g. a light device body), split it again
    for _ in range(2):
        if np.count_nonzero(th) <= 0.3 * th.size:
            break
        bright = gray[gray > t1]
        if bright.size < 50:
            break
        t1, _ = cv2.threshold(bright.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        th = np.where(gray > t1, 255, 0).astype(np.uint8)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
    contours, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    sub_area = sub.shape[0] * sub.shape[1]
    out: list[list[int]] = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        a = bw * bh
        if a < min_area or a > max_area_frac * sub_area or bh < 10:
            continue
        aspect = bw / max(1, bh)
        if not (min_aspect <= aspect <= max_aspect):
            continue
        fill = cv2.contourArea(c) / max(1, a)
        if fill < min_fill:
            continue
        out.append([x + rx1, y + ry1, x + bw + rx1, y + bh + ry1])
    return _nms(out)


def _cluster_rows(boxes: list[list[int]]) -> list[list[list[int]]]:
    rows: list[list[list[int]]] = []
    for b in sorted(boxes, key=lambda b: (b[1] + b[3]) / 2):
        cy = (b[1] + b[3]) / 2
        hgt = b[3] - b[1]
        for row in rows:
            rcy = sum((x[1] + x[3]) / 2 for x in row) / len(row)
            if abs(rcy - cy) <= 0.6 * hgt:
                row.append(b)
                break
        else:
            rows.append([b])
    return rows


def _largest_mid_gray_region(rgb: np.ndarray) -> Optional[list[int]]:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    mask = cv2.inRange(gray, 120, 225)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    x, y, bw, bh = cv2.boundingRect(c)
    if bw * bh < 0.05 * gray.size:
        return None
    return [x, y, x + bw, y + bh]


def propose_rois(rgb: np.ndarray) -> list[dict]:
    """Heuristic full-image ROI proposal: terminal rows (>=2 aligned labels), device ID label
    (isolated label above the rows) and device body. Returns [{'roi_type', 'bbox'}].
    Returns an empty list when the geometry is not recognisable - never fabricates boxes."""
    h, w = rgb.shape[:2]
    boxes = propose_label_boxes(rgb)
    if not boxes:
        return []
    rows = _cluster_rows(boxes)
    multi = sorted([r for r in rows if len(r) >= 2], key=lambda r: min(b[1] for b in r))
    singles = [r[0] for r in rows if len(r) == 1]
    proposals: list[dict] = []
    for name, row in zip(("upper_terminal_row", "lower_terminal_row"), multi[:2]):
        u = union_box(row)
        bh = max(b[3] - b[1] for b in row)
        bw = max(b[2] - b[0] for b in row)
        # include context above the row (terminal markings) and to the sides
        proposals.append({"roi_type": name, "bbox": clamp_box([u[0] - bw * 0.3, u[1] - bh * 2.2,
                                                               u[2] + bw * 0.3, u[3] + bh * 0.8], w, h)})
    if multi and singles:
        top_row_y = min(b[1] for b in multi[0])
        above = [b for b in singles if b[3] < top_row_y]
        if above:
            idb = min(above, key=lambda b: b[1])
            bh = idb[3] - idb[1]
            proposals.append({"roi_type": "device_id", "bbox": clamp_box([idb[0] - bh * 0.4, idb[1] - bh * 0.4,
                                                                       idb[2] + bh * 0.4, idb[3] + bh * 0.4], w, h)})
    body = _largest_mid_gray_region(rgb)
    if body:
        proposals.append({"roi_type": "device", "bbox": body})
    return proposals
