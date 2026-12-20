"""Optional OpenCV diagnostic overlays for spatial evidence (drawn on a copy).

Conventions (BGR):
  device body          blue, solid (dashed when the device cannot be confirmed)
  association regions  grey, dashed; row limits as dashed horizontal lines
  boundary zones       orange, dashed
  accepted association green, solid, tag "<device>/<U|L>"
  ambiguous            yellow, dashed, tag "?"
  conflicting          red, dashed, tag "!"
  unassigned/invalid   magenta, dashed, tag "-"
  verified slots       cyan, solid, slot ID
  provisional slots    cyan, dashed, slot ID + "~"
No wire paths or connection lines are drawn; the overlay never implies electrical connectivity.
"""
from __future__ import annotations

import cv2
import numpy as np

from inspection_engine.annotation import ascii_label, draw_box
from .engine import require_spatial_integrity
from .images import load_bound_image
from .slot_localization import check_reference

from .schemas import AssociationStatus as S, SpatialEvidence
from .slot_schemas import TerminalSlotModel

FONT = cv2.FONT_HERSHEY_SIMPLEX
BLUE, GREY, ORANGE = (255, 96, 0), (150, 150, 150), (0, 140, 255)
GREEN, YELLOW, RED, MAGENTA, CYAN = (0, 190, 0), (0, 215, 255), (0, 0, 230), (200, 0, 200), (230, 200, 0)
STATUS_STYLE = {
    S.PROVIDER_SUPPORTED: (GREEN, False, ""), S.GEOMETRY_SUPPORTED: (GREEN, False, ""),
    S.AMBIGUOUS: (YELLOW, True, "?"), S.INSUFFICIENT_EVIDENCE: (YELLOW, True, "?"),
    S.CONFLICTING: (RED, True, "!"), S.UNASSIGNED: (MAGENTA, True, "-"), S.INVALID_GEOMETRY: (MAGENTA, True, "-"),
}


def _int_box(box, w, h):
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    x0, y0 = min(max(x0, 0), w - 1), min(max(y0, 0), h - 1)
    x1, y1 = min(max(x1, x0 + 1), w), min(max(y1, y0 + 1), h)
    return [x0, y0, x1, y1]


def _text(img, text, x, y, color, scale, thick, occupied, avoid):
    text = ascii_label(text)[:80]
    (tw, th), base = cv2.getTextSize(text, FONT, scale, thick)
    h, w = img.shape[:2]
    def overlap(a, b):
        return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))

    step = th + base + 5
    options = [(x, y), (x, y - step), (x, y + step), (x, y - 2 * step), (x, y + 2 * step),
               (x + tw + 5, y), (x - tw - 5, y)]
    best = None
    for i, (px, py) in enumerate(options):
        px = int(min(max(px, 0), max(0, w - tw - 2)))
        py = int(min(max(py, th + 2), max(th + 2, h - base - 1)))
        rect = (px, py - th - 2, px + tw + 2, py + base)
        score = (sum(overlap(rect, r) for r in occupied) * 10 +
                 sum(overlap(rect, r) for r in avoid), i)
        if best is None or score < best[0]:
            best = score, px, py, rect
    _, x, y, rect = best
    cv2.rectangle(img, (x, y - th - 2), (x + tw + 2, y + base), color, -1)
    cv2.putText(img, text, (x + 1, y), FONT, scale, (0, 0, 0), thick, cv2.LINE_AA)
    occupied.append(rect)


def annotate_spatial(image_rgb: np.ndarray, evidence: SpatialEvidence, slot_model: TerminalSlotModel | None = None,
                     *, show_regions: bool = True) -> np.ndarray:
    """Return a BGR overlay from a bound image path, bytes or RGB array."""
    evidence = require_spatial_integrity(evidence)
    if isinstance(image_rgb, np.ndarray):
        if image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
            raise ValueError("Expected an RGB image array of shape HxWx3")
        if evidence.source.image_width is not None and (image_rgb.shape[1], image_rgb.shape[0]) != (
                evidence.source.image_width, evidence.source.image_height):
            raise ValueError("Image size does not match spatial evidence")
    image_rgb = load_bound_image(image_rgb, evidence.source)
    if slot_model is not None:
        check_reference(slot_model, None)
        if slot_model.reference.spatial_sha256 != evidence.spatial_sha256:
            raise ValueError("Slot regions require their bound reference spatial evidence")
    h, w = image_rgb.shape[:2]
    src = evidence.source
    if src.image_width is not None and (src.image_width, src.image_height) != (w, h):
        raise ValueError("Image size does not match spatial evidence")
    img = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR)
    base = min(w, h)
    t = max(1, round(base / 700))
    scale = float(np.clip(base / 1600, 0.3, 0.9))
    tt = max(1, round(scale * 1.4))
    labels = []
    avoid = [tuple(a.ferrule_box_px) for a in evidence.associations if a.ferrule_box_px]
    if show_regions:
        for z in evidence.boundary_zones:
            draw_box(img, _int_box(z.box_px, w, h), ORANGE, t, dashed=True)
    for f in evidence.frames:
        if not f.box_px:
            continue
        if show_regions and f.regions:
            for region in (f.regions.upper, f.regions.lower):
                draw_box(img, _int_box(region.box_px, w, h), GREY, t, dashed=True)
            x0, y0, x1, y1 = f.box_px
            for v in (f.regions.upper_row_limit_v, f.regions.lower_row_limit_v):
                y = int(round(y0 + v * (y1 - y0)))
                for x in range(x0, x1, 12):
                    cv2.line(img, (x, y), (min(x + 6, x1 - 1), y), GREY, t)
        draw_box(img, f.box_px, BLUE, t, dashed=f.eligibility != "eligible")
        labels.append((f"{f.device_obs_id}" + ("" if f.eligibility == "eligible" else " !"),
                       f.box_px[0] + 3, f.box_px[1] + 19, BLUE, scale, tt))
    if slot_model is not None:
        for d in slot_model.devices:
            for s in d.slots():
                provisional = s.verification_status == "provisional"
                draw_box(img, _int_box(s.connection_region_px, w, h), CYAN, t, dashed=provisional)
                edge = d.box_px[1] + 43 if s.row == "upper" else d.box_px[3] - 5
                labels.append((s.slot_id + ("~" if provisional else ""), s.connection_region_px[0],
                               edge, CYAN, scale * 0.8, tt))
    for a in evidence.associations:
        if not a.ferrule_box_px:
            continue
        color, dashed, tag = STATUS_STYLE[a.status]
        draw_box(img, a.ferrule_box_px, color, t + 1, dashed=dashed)
        if a.selected_parent_device_id:
            label = f"{a.selected_parent_device_id}/{a.selected_row[0].upper()}"
        else:
            cands = "|".join(a.candidate_parent_device_ids[:3])
            label = f"{tag} {cands}".strip()
        labels.insert(0, (label, a.ferrule_box_px[0], a.ferrule_box_px[3] + 14, color, scale * 0.8, tt))
    occupied = []
    for label in labels:
        _text(img, *label, occupied, avoid)
    return img
