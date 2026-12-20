"""Offline, conservative review-region suggestions for unexplained structures.

These uncalibrated image features never create device observations or issue
network requests. They are useful for inspecting potential coverage gaps.
"""
from __future__ import annotations

import cv2
import numpy as np


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _intersection(a, b):
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def _similar(a, b):
    aw, ah = a[2] - a[0], a[3] - a[1]
    bw, bh = b[2] - b[0], b[3] - b[1]
    return bw > 0 and bh > 0 and .55 <= aw / bw <= 1.8 and .55 <= ah / bh <= 1.8


def plan_review_regions(rgb, perception, *, max_regions=4):
    """Return source-pixel candidate regions supported by multiple visual cues."""
    if not 0 <= max_regions <= 16:
        raise ValueError("max_regions must be between 0 and 16")
    if not max_regions:
        return []
    h, w = rgb.shape[:2]
    scale = min(1, 1600 / max(w, h))
    small = cv2.resize(rgb, (max(1, round(w * scale)), max(1, round(h * scale))))
    sh, sw = small.shape[:2]
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    label_mask = cv2.inRange(hsv, (18, 65, 65), (45, 255, 255))
    known = [d.device.box_px for d in [*perception.devices, *perception.partial_devices] if d.device.box_px]
    unassigned = [o.box_px for o in perception.unassigned if o.kind == "ferrule" and o.box_px]
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if min(bw, bh) < 18 or bw * bh > sw * sh * .55:
            continue
        poly = cv2.approxPolyDP(contour, .025 * cv2.arcLength(contour, True), True)
        if len(poly) != 4 or not cv2.isContourConvex(poly) or cv2.contourArea(poly) / (bw * bh) < .72:
            continue
        box = (round(x * w / sw), round(y * h / sh), round((x + bw) * w / sw), round((y + bh) * h / sh))
        if any(_intersection(box, k) / min(_area(box), _area(k)) > .25 for k in known):
            continue
        label_fraction = cv2.countNonZero(label_mask[y:y + bh, x:x + bw]) / (bw * bh)
        cues = ["rectangular_structure"]
        if .025 <= label_fraction <= .8:
            cues.append("label_color_region")
        if any(_similar(box, k) for k in known):
            cues.append("similar_to_detected_device")
        if any(_intersection((max(0, box[0] - (box[2] - box[0]) // 3),
                              max(0, box[1] - (box[3] - box[1]) // 3),
                              min(w, box[2] + (box[2] - box[0]) // 3),
                              min(h, box[3] + (box[3] - box[1]) // 3)), f) for f in unassigned):
            cues.append("near_unassigned_ferrule")
        candidates.append((box, cues))

    candidates = sorted(candidates, key=lambda item: (-_area(item[0]), item[0]))[:256]
    results = []
    for box, cues in candidates:
        if any(other != box and _similar(box, other) and "label_color_region" in other_cues
               for other, other_cues in candidates):
            cues.append("repeated_structure")
        if "label_color_region" not in cues or not any(c in cues for c in (
                "similar_to_detected_device", "near_unassigned_ferrule", "repeated_structure")):
            continue
        if any(_intersection(box, r["box_px"]) / min(_area(box), _area(r["box_px"])) > .35 for r in results):
            continue
        results.append({"box_px": list(box), "evidence": cues, "review_only": True})
    results.sort(key=lambda r: (-len(r["evidence"]), r["box_px"]))
    return results[:max_regions]
