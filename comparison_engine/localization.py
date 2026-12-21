"""Drawing-ready defect localization for Phase 5 and an optional OpenCV test visualizer.

Red defect and green match annotations use solid lines for observed boxes, dashed lines for
projected expected positions of missing ferrules. Projected boxes are produced only from an
accepted, reliable alignment and are labelled `projected_expected`; nothing is fabricated.
"""
from __future__ import annotations

import cv2
import numpy as np

from .geometry import clip_box
from .schemas import IssueRecord, LocalizationItem


def build_items(issues: list[IssueRecord], width: int, height: int, ref_width: int, ref_height: int) -> list[LocalizationItem]:
    items: list[LocalizationItem] = []
    for issue in issues:
        if issue.category != "defect":
            continue
        role = "defect"
        boxes = []
        if issue.code == "SWAPPED_FERRULES":
            for member in issue.diagnostics.get("members", []):
                if member.get("observed_box_px"):
                    boxes.append((member["observed_box_px"], "observed", "solid", member.get("observed_obs_id"), member.get("observed_label")))
        elif issue.observed_box_px:
            boxes.append((issue.observed_box_px, "observed", "solid", issue.observed_obs_id, issue.observed_label))
        elif issue.projected_expected_box_px:
            boxes.append((issue.projected_expected_box_px, "projected_expected", "dashed", issue.expected_obs_id, issue.expected_label))
        for box, source, style, obs_id, label in boxes:
            clipped, was_clipped = clip_box(box, width, height)
            if clipped is not None:
                items.append(LocalizationItem(issue_id=issue.issue_id, code=issue.code, image_role="inspection", box_px=clipped,
                                              geometry_source=source, color_role=role, line_style=style, obs_id=obs_id,
                                              label=label, clipped=was_clipped))
        ref_boxes = []
        if issue.code == "SWAPPED_FERRULES":
            ref_boxes = [(m.get("expected_box_px"), m.get("expected_obs_id"), m.get("expected_label"))
                         for m in issue.diagnostics.get("members", []) if m.get("expected_box_px")]
        elif issue.expected_box_px:
            ref_boxes = [(issue.expected_box_px, issue.expected_obs_id, issue.expected_label)]
        for box, obs_id, label in ref_boxes:
            clipped, was_clipped = clip_box(box, ref_width, ref_height)
            if clipped is not None:
                items.append(LocalizationItem(issue_id=issue.issue_id, code=issue.code, image_role="reference", box_px=clipped,
                                              geometry_source="reference_expected", color_role="context", line_style="solid",
                                              obs_id=obs_id, label=label, clipped=was_clipped))
    return items


_COLORS = {"defect": (0, 0, 255), "context": (0, 0, 255)}


def display_geometry(item: LocalizationItem) -> dict[str, int] | None:
    """Convert the stored half-open pixel box to a rectangle for display."""
    if len(item.box_px) != 4:
        return None
    x0, y0, x1, y1 = item.box_px
    if x1 <= x0 or y1 <= y0:
        return None
    return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}


def _dashed_rect(img, p0, p1, color, thickness=2, dash=10):
    x0, y0 = p0
    x1, y1 = p1
    for xa in range(x0, x1, dash * 2):
        cv2.line(img, (xa, y0), (min(xa + dash, x1), y0), color, thickness)
        cv2.line(img, (xa, y1), (min(xa + dash, x1), y1), color, thickness)
    for ya in range(y0, y1, dash * 2):
        cv2.line(img, (x0, ya), (x0, min(ya + dash, y1)), color, thickness)
        cv2.line(img, (x1, ya), (x1, min(ya + dash, y1)), color, thickness)


def draw(image_rgb: np.ndarray, items: list[LocalizationItem], image_role: str = "inspection") -> np.ndarray:
    """Return a BGR copy with localization boxes drawn for offline visualization."""
    out = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR).copy()
    for item in items:
        if item.image_role != image_role or item.color_role not in _COLORS:
            continue
        geometry = display_geometry(item)
        if not geometry:
            continue
        x0, y0 = geometry["x"], geometry["y"]
        x1, y1 = x0 + geometry["width"], y0 + geometry["height"]
        color = _COLORS[item.color_role]
        if item.line_style == "dashed":
            _dashed_rect(out, (x0, y0), (x1 - 1, y1 - 1), color)
        else:
            cv2.rectangle(out, (x0, y0), (x1 - 1, y1 - 1), color, 2)
        cv2.putText(out, item.code[:18], (x0, max(12, y0 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color, 1, cv2.LINE_AA)
    return out


def draw_comparison(image_rgb, result, image_role="inspection"):
    """Draw confirmed defects and positively matched fields on a canonical image."""
    out = draw(image_rgb, result.localization, image_role)
    field = "observed_box_px" if image_role == "inspection" else "expected_box_px"
    for record in [result.device, result.device_id, *result.upper, *result.lower]:
        box = getattr(record, field, None) if record else None
        if record and record.status == "MATCH" and box and display_geometry(type("Box", (), {"box_px": box})()):
            x0, y0, x1, y1 = box
            cv2.rectangle(out, (x0, y0), (x1 - 1, y1 - 1), (40, 170, 40), 2)
    return out
