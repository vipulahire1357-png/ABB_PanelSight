"""Deterministic OpenCV comparison annotation (no generative models).

Solid outlines are observed inspection objects; dashed outlines are projected expected
positions transformed from the Golden Reference. Colours: red = confirmed defect,
green = reliably matched. Incomplete evidence is left unmarked. Green never certifies electrical
correctness beyond the compared evidence. Boxes are half-open; OpenCV draws to x1-1, y1-1.
"""
from __future__ import annotations

import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .schemas import HierarchicalComparisonResult, Verdict
from inspection_engine.issue_policy import operator_finding

RED, GREEN, GREY = (15, 0, 255), (40, 170, 40), (170, 170, 170)
COLOUR = {Verdict.FAIL: RED, Verdict.PASS: GREEN}
MISSING_STATUSES = {"MISSING_FERRULE", "SUSPECTED_MISSING_FERRULE", "RELOCATED_ELSEWHERE"}
WIRING_PROJECTED = {"MISSING_FERRULE", "SUSPECTED_MISSING_FERRULE", "RELOCATED_ELSEWHERE", "WRONG_TERMINAL_POSITION",
                    "UNCERTAIN"}


def _to_bgr(image) -> np.ndarray:
    if isinstance(image, np.ndarray):
        if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("Expected a uint8 HxWx3 RGB array")
        return np.ascontiguousarray(image[:, :, ::-1]).copy()
    raw = Path(image).read_bytes() if isinstance(image, (str, Path)) else bytes(image)
    with Image.open(io.BytesIO(raw)) as im:
        return np.ascontiguousarray(np.asarray(im.convert("RGB"), np.uint8)[:, :, ::-1]).copy()


def _clip(box, w, h):
    if not box:
        return None
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
    return (x0, y0, x1 - 1, y1 - 1) if x1 - x0 >= 2 and y1 - y0 >= 2 else None


def _solid(img, box, colour, thickness):
    if colour is None:
        return None
    b = _clip(box, img.shape[1], img.shape[0])
    if b:
        cv2.rectangle(img, (b[0], b[1]), (b[2], b[3]), colour, thickness, cv2.LINE_8)
    return b


def _dashed(img, box, colour, thickness, dash=8, gap=5):
    if colour is None:
        return None
    b = _clip(box, img.shape[1], img.shape[0])
    if not b:
        return None
    x0, y0, x1, y1 = b
    for (ax, ay), (bx, by) in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        length = max(abs(bx - ax), abs(by - ay))
        for start in range(0, length, dash + gap):
            end = min(length, start + dash)
            p = (ax + (bx - ax) * start // max(1, length), ay + (by - ay) * start // max(1, length))
            q = (ax + (bx - ax) * end // max(1, length), ay + (by - ay) * end // max(1, length))
            cv2.line(img, p, q, colour, thickness, cv2.LINE_8)
    return b


def _tag(img, b, text, colour, scale):
    if not b or not text:
        return
    y = b[1] - 4 if b[1] > 14 else b[3] + 12
    cv2.putText(img, text[:28], (b[0], y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text[:28], (b[0], y), cv2.FONT_HERSHEY_SIMPLEX, scale, colour, 1, cv2.LINE_AA)


def render_comparison(result: HierarchicalComparisonResult, inspection_image, *, legend: bool = True) -> np.ndarray:
    """Return a BGR annotation of the inspection image. The input image is not modified."""
    img = _to_bgr(inspection_image)
    h, w = img.shape[:2]
    t = max(1, round(min(w, h) / 600))
    scale = max(0.35, min(w, h) / 1600)
    for d in result.devices:
        colour = COLOUR.get(d.verdict)
        if d.inspection_device_obs_id and d.observed_box_px:
            b = _solid(img, d.observed_box_px, colour, t)
            _tag(img, b, f"{d.reference_device_key or d.inspection_device_obs_id} {'MATCH' if d.verdict == Verdict.PASS else 'DEFECT'}", colour, scale)
        elif d.projected_expected_box_px:
            b = _dashed(img, d.projected_expected_box_px, colour, t + 1)
            _tag(img, b, f"{d.reference_device_key} expected", colour, scale)
        if d.label.observed_box_px:
            b = _solid(img, d.label.observed_box_px, COLOUR.get(d.label.verdict), t)
            _tag(img, b, d.label.observed_text or d.label.status, COLOUR.get(d.label.verdict), scale)
        for row in (d.upper, d.lower):
            if not row:
                continue
            for s in row.slots:
                for o in s.observed:
                    b = _solid(img, o.box_px, COLOUR.get(o.verdict), t)
                    _tag(img, b, (o.text or "?") + ("" if o.verdict == Verdict.PASS else " !"), COLOUR.get(o.verdict), scale)
                if s.status in MISSING_STATUSES and s.projected_expected_box_px:
                    b = _dashed(img, s.projected_expected_box_px, COLOUR.get(s.verdict), t)
                    expected = ", ".join(e.text or "?" for e in s.expected)
                    _tag(img, b, f"exp {expected}", COLOUR.get(s.verdict), scale)
    for dw in getattr(result, "wiring", []) or []:
        for row in (dw.upper, dw.lower):
            for f in row.ferrules:
                colour = COLOUR.get(f.verdict)
                if f.observed_box_px:
                    b = _solid(img, f.observed_box_px, colour, t)
                    _tag(img, b, (f.observed_text or "?") + ("" if f.verdict == Verdict.PASS else " !"), colour, scale)
                if f.projected_expected_box_px and f.status in WIRING_PROJECTED:
                    b = _dashed(img, f.projected_expected_box_px, colour, t)
                    _tag(img, b, f"exp {f.expected_text or '?'}", colour, scale)
    for u in result.unmatched_observations:
        if u.reason != "outside_inspected_regions":
            known = {f.finding_id for f in result.findings if f.category == "defect" and operator_finding(f)}
            if any(i in known for i in u.finding_ids):
                _solid(img, u.box_px, RED, t)
    if legend:
        label = {Verdict.PASS: "MATCH", Verdict.FAIL: "DEFECT", Verdict.REVIEW: "Incomplete", Verdict.INCOMPLETE: "Incomplete"}.get(result.status, result.status.value)
        lines = [(label, COLOUR.get(result.status, GREY)), ("solid: observed", GREY),
                 ("dashed: projected expected", GREY), ("red defect / green match", GREY)]
        for k, (text, colour) in enumerate(lines):
            y = int(18 * scale / 0.5) * (k + 1)
            cv2.putText(img, text, (6, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(img, text, (6, y), cv2.FONT_HERSHEY_SIMPLEX, scale, colour, 1, cv2.LINE_AA)
    return img
