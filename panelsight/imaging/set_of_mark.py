"""Set-of-Mark overlays: deterministic numbering and non-occluding labels."""
from __future__ import annotations

from typing import Sequence

import cv2
import numpy as np

MARK_COLOR = (255, 0, 15)       # ABB red (RGB)
LABEL_BG = (255, 255, 255)
LABEL_FG = (0, 0, 0)


def order_boxes(items: Sequence[tuple[str, Sequence[int]]], reading_order: str = "left_to_right") -> list[str]:
    """Deterministic ordering: group into visual lines (top->bottom), then by x per reading order.
    Ties broken by id. Ordering is presentational only - it never proves terminal identity."""
    if not items:
        return []
    rows: list[list[tuple[str, Sequence[int]]]] = []
    for cid, b in sorted(items, key=lambda it: ((it[1][1] + it[1][3]) / 2, it[0])):
        cy = (b[1] + b[3]) / 2
        placed = False
        for row in rows:
            ry1 = min(x[1][1] for x in row)
            ry2 = max(x[1][3] for x in row)
            if ry1 <= cy <= ry2:
                row.append((cid, b))
                placed = True
                break
        if not placed:
            rows.append([(cid, b)])
    out: list[str] = []
    rev = reading_order == "right_to_left"
    for row in rows:
        row.sort(key=lambda it: (((it[1][0] + it[1][2]) / 2) * (-1 if rev else 1), it[0]))
        out.extend(cid for cid, _ in row)
    return out


def _overlaps(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def place_labels(boxes: Sequence[Sequence[int]], texts: Sequence[str], size: tuple[int, int],
                 font_scale: float, thickness: int) -> list[list[int]]:
    """Choose a label rectangle per box OUTSIDE the box (above, below, left, right),
    avoiding other boxes and previously placed labels where possible."""
    w, h = size
    placed: list[list[int]] = []
    font = cv2.FONT_HERSHEY_SIMPLEX
    for i, (b, t) in enumerate(zip(boxes, texts)):
        (tw, th), base = cv2.getTextSize(t, font, font_scale, max(1, thickness - 1))
        lw, lh = tw + 6, th + base + 6
        x1, y1, x2, y2 = b
        options = [
            [x1, y1 - lh - 2, x1 + lw, y1 - 2],             # above
            [x1, y2 + 2, x1 + lw, y2 + 2 + lh],             # below
            [x1 - lw - 2, y1, x1 - 2, y1 + lh],             # left
            [x2 + 2, y1, x2 + 2 + lw, y1 + lh],             # right
        ]
        chosen = None
        for o in options:
            if o[0] < 0 or o[1] < 0 or o[2] > w or o[3] > h:
                continue
            if any(_overlaps(o, ob) for ob in boxes) or any(_overlaps(o, p) for p in placed):
                continue
            chosen = o
            break
        if chosen is None:  # fallback: first in-bounds option, clamped (may overlap in very crowded crops)
            o = options[0]
            dx = max(0, -o[0]) - max(0, o[2] - w)
            dy = max(0, -o[1]) - max(0, o[3] - h)
            chosen = [o[0] + dx, o[1] + dy, o[2] + dx, o[3] + dy]
        placed.append([int(v) for v in chosen])
    return placed


def draw_marks(crop_rgb: np.ndarray, marks: Sequence[tuple[int, Sequence[int]]],
               thickness: int = 2, font_scale: float = 0.6) -> np.ndarray:
    """Return a NEW image with thin boxes and [n] tags. The input crop is not modified."""
    out = crop_rgb.copy()
    h, w = out.shape[:2]
    boxes = [list(map(int, b)) for _, b in marks]
    texts = [f"[{m}]" for m, _ in marks]
    labels = place_labels(boxes, texts, (w, h), font_scale, thickness)
    for b in boxes:
        cv2.rectangle(out, (b[0], b[1]), (b[2] - 1, b[3] - 1), MARK_COLOR, thickness, cv2.LINE_AA)
    font = cv2.FONT_HERSHEY_SIMPLEX
    for (lbl, t) in zip(labels, texts):
        cv2.rectangle(out, (lbl[0], lbl[1]), (lbl[2], lbl[3]), LABEL_BG, -1)
        cv2.rectangle(out, (lbl[0], lbl[1]), (lbl[2], lbl[3]), MARK_COLOR, 1)
        (tw, th), base = cv2.getTextSize(t, font, font_scale, max(1, thickness - 1))
        cv2.putText(out, t, (lbl[0] + 3, lbl[3] - base - 2), font, font_scale, LABEL_FG, max(1, thickness - 1), cv2.LINE_AA)
    return out
