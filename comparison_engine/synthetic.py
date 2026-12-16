"""Synthetic, non-confidential reference/inspection pair generator for tests and evaluation.

Produces exact panelsight.golden_reference.v1 / panelsight.inspection.v1 envelopes with
panelsight.perception.v1 perception, canonical PNG bytes and matching SHA-256 bindings, so
the real evidence-validation path is exercised. Images contain a seeded textured device body
(identical for reference and inspection, as for one physical device type) so that image
registration can be tested. No ABB images are used.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import cv2
import numpy as np

BASE_W, BASE_H = 900, 600
DEVICE = [252, 150, 648, 450]
DEVICE_ID_BOX = [378, 270, 522, 321]
UPPER_Y = (30, 120)
LOWER_Y = (480, 570)
FERRULE_W = 50
PIXEL_FMT = "[x_min, y_min, x_max, y_max] integer pixels, half-open, orientation-corrected original image"
AI_FMT = "[y_min, x_min, y_max, x_max] normalized 0-1000 relative to the sent image"


@dataclass
class Spec:
    upper: list[str | None]
    lower: list[str | None]
    device_name: str = "VMR"
    device_id: str = "BAR1"
    slots_upper: int | None = None
    slots_lower: int | None = None


def default_spec() -> Spec:
    return Spec(upper=["-BAR1-L1", "-BAR1-L2", "-BAR1-L3", "-BAR1-L4"], lower=["-BAR1-11", "-BAR1-12", "-BAR1-13"])


def slot_box(row: str, k: int, n: int) -> list[int]:
    dx0, dx1 = DEVICE[0], DEVICE[2]
    cx = dx0 + (k + 0.5) * (dx1 - dx0) / n
    y0, y1 = UPPER_Y if row == "upper" else LOWER_Y
    return [int(round(cx - FERRULE_W / 2)), y0, int(round(cx + FERRULE_W / 2)), y1]


def scene_boxes(spec: Spec) -> dict[str, Any]:
    out: dict[str, Any] = {"device": list(DEVICE), "device_id": list(DEVICE_ID_BOX), "upper": [], "lower": []}
    for row, labels, n in (("upper", spec.upper, spec.slots_upper), ("lower", spec.lower, spec.slots_lower)):
        n = n or len(labels)
        for k, label in enumerate(labels):
            if label is not None:
                out[row].append((label, slot_box(row, k, n)))
    return out


def render(spec: Spec, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.full((BASE_H, BASE_W, 3), 232, np.uint8)
    x0, y0, x1, y1 = DEVICE
    cv2.rectangle(img, (x0, y0), (x1 - 1, y1 - 1), (110, 112, 120), -1)
    for _ in range(140):  # stable device-body texture (screws, vents, printed marks)
        kind = rng.integers(0, 3)
        px, py = int(rng.integers(x0 + 6, x1 - 6)), int(rng.integers(y0 + 6, y1 - 6))
        color = tuple(int(c) for c in rng.integers(20, 250, 3))
        if kind == 0:
            cv2.circle(img, (px, py), int(rng.integers(3, 12)), color, -1)
        elif kind == 1:
            cv2.rectangle(img, (px, py), (min(x1 - 2, px + int(rng.integers(5, 30))), min(y1 - 2, py + int(rng.integers(5, 20)))), color, -1)
        else:
            cv2.line(img, (px, py), (min(x1 - 2, px + int(rng.integers(-25, 25))), min(y1 - 2, py + int(rng.integers(-25, 25)))), color, 2)
    boxes = scene_boxes(spec)
    ix0, iy0, ix1, iy1 = boxes["device_id"]
    cv2.rectangle(img, (ix0, iy0), (ix1 - 1, iy1 - 1), (255, 255, 255), -1)
    cv2.putText(img, spec.device_id[:8], (ix0 + 8, iy1 - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    for row in ("upper", "lower"):
        for label, (bx0, by0, bx1, by1) in boxes[row]:
            wire_y = (0, by0) if row == "upper" else (by1, BASE_H)
            cx = (bx0 + bx1) // 2
            cv2.line(img, (cx, wire_y[0]), (cx, wire_y[1]), (40, 40, 160), 6)
            cv2.rectangle(img, (bx0, by0), (bx1 - 1, by1 - 1), (250, 250, 250), -1)
            cv2.putText(img, label[-2:], (bx0 + 6, (by0 + by1) // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
    return img


# ---------------------------------------------------------------- transforms
def T(dx: float, dy: float) -> np.ndarray:
    return np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], float)


def S(s: float, sy: float | None = None) -> np.ndarray:
    return np.array([[s, 0, 0], [0, s if sy is None else sy, 0], [0, 0, 1]], float)


def R(deg: float, cx: float = BASE_W / 2, cy: float = BASE_H / 2) -> np.ndarray:
    a = math.radians(deg)
    rot = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]], float)
    return T(cx, cy) @ rot @ T(-cx, -cy)


def P(px: float, py: float) -> np.ndarray:
    """Mild perspective about the image centre."""
    return T(BASE_W / 2, BASE_H / 2) @ np.array([[1, 0, 0], [0, 1, 0], [px, py, 1]], float) @ T(-BASE_W / 2, -BASE_H / 2)


def project(H: np.ndarray, box) -> list[float]:
    pts = np.array([[box[0], box[1], 1], [box[2], box[1], 1], [box[2], box[3], 1], [box[0], box[3], 1]], float).T
    q = H @ pts
    xs, ys = q[0] / q[2], q[1] / q[2]
    return [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]


def to_px(box, w: int, h: int) -> list[int] | None:
    x0, y0 = max(0, math.floor(box[0])), max(0, math.floor(box[1]))
    x1, y1 = min(w, math.ceil(box[2])), min(h, math.ceil(box[3]))
    if x0 >= x1 or y0 >= y1:
        return None
    return [int(x0), int(y0), int(x1), int(y1)]


def warp(rgb: np.ndarray, H: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    return cv2.warpPerspective(rgb, H, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(232, 232, 232))


def png_bytes(rgb: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    assert ok
    return buf.tobytes()


# ---------------------------------------------------------------- perception / envelopes
def _ai(box, w, h):
    x0, y0, x1, y1 = box
    return [round(y0 * 1000 / h, 3), round(x0 * 1000 / w, 3), round(y1 * 1000 / h, 3), round(x1 * 1000 / w, 3)]


def _obs(obs_id, kind, row, text, box, w, h):
    return {"obs_id": obs_id, "kind": kind, "row": row, "text": text, "status": "ok", "box_px": box,
            "box_ai": _ai(box, w, h) if box else None, "raw_box": None, "box_valid": box is not None, "candidates": [],
            "extraction_flags": [], "issues": [], "needs_review": False,
            "provenance": {"source": "primary_extraction", "primary_text": text, "primary_status": "ok", "verification": None}}


def perception(boxes: dict, image_sha: str, w: int, h: int, *, device_name="VMR", device_id="BAR1",
               rows: dict | None = None, inspection_id: str | None = None) -> dict:
    def sort(items):
        return sorted(items, key=lambda it: ((it[1][0] + it[1][2]) / 2, (it[1][1] + it[1][3]) / 2))
    upper = [_obs(f"U{i:02d}", "ferrule", "upper", t, b, w, h) for i, (t, b) in enumerate(sort(boxes["upper"]), 1)]
    lower = [_obs(f"L{i:02d}", "ferrule", "lower", t, b, w, h) for i, (t, b) in enumerate(sort(boxes["lower"]), 1)]
    dev = boxes["device"]
    did = boxes["device_id"]
    return {
        "schema_version": "panelsight.perception.v1", "inspection_id": inspection_id or uuid.uuid4().hex,
        "timestamp": "2026-12-16T00:00:00+00:00", "status": "COMPLETE",
        "image": {"name": "crop.png", "sha256": image_sha, "source_format": "PNG", "original_width": w, "original_height": h,
                  "sent_width": w, "sent_height": h, "scale_x": 1.0, "scale_y": 1.0, "exif_orientation": None, "transforms": []},
        "coordinates": {"ai_box": AI_FMT, "box_px": PIXEL_FMT, "sort_order": "upper and lower rows independently left-to-right by box center x"},
        "device": {"obs_id": "DEVICE", "name": device_name, "status": "ok", "box_px": dev, "box_ai": _ai(dev, w, h) if dev else None,
                   "raw_box": None, "box_valid": dev is not None, "extraction_flags": [], "issues": [], "needs_review": False},
        "device_id": None if device_id is None else _obs("DEVICE_ID", "device_id", None, device_id, did, w, h),
        "upper": upper, "lower": lower, "unassigned": [],
        "rows": rows or {"upper": "present" if upper else "empty", "lower": "present" if lower else "empty"},
        "devices_reported": 1, "model_issues": [], "response_flags": [], "issues": [],
        "image_quality": {"blur_score": 300.0, "mean_brightness": 180.0, "clipped_fraction": 0.0, "dark_fraction": 0.0,
                          "warnings": [], "thresholds_provisional": True},
        "verification": {"enabled": False, "candidates": 0, "calls": 0, "resolved": 0, "confirmed": 0, "conflicts": 0,
                         "unresolved": 0, "failed": 0, "skipped": 0},
        "provider": {"name": "ABBY", "model": "gemini-3.8-flash", "endpoint_path": "/api/v1/chat/completions", "prompt_version": "extract.v1"},
        "metrics": {"api_requests": 1, "retries": 0, "verification_calls": 0, "token_usage_source": "unavailable"},
        "error": None,
    }


def dumps(meta: dict) -> bytes:
    return (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


PROJECT_ID = "11111111-1111-4111-8111-111111111111"
REFERENCE_ID = "22222222-2222-4222-8222-222222222222"


def reference_envelope(perc: dict, png: bytes, *, original: dict | None = None, corrections: list | None = None,
                       ref_id: str = REFERENCE_ID, project_id: str = PROJECT_ID, device_class: str = "VMR", version: int = 1) -> dict:
    return {"metadata_schema_version": "panelsight.golden_reference.v1", "golden_reference_id": ref_id, "version": version,
            "project": {"id": project_id, "folder_id": "33333333-3333-4333-8333-333333333333", "name": "Synthetic Project"},
            "device_class": {"id": ref_id, "name": device_class}, "device_name": (perc.get("device") or {}).get("name") or "",
            "admin_name": "Synthetic Admin", "description": "", "crop_box": {}, "submitted_at": "2026-12-16T00:00:00+00:00",
            "filenames": {"source": "0000_source.png", "image": "0000_golden_reference.png",
                          "annotated": "0000_golden_reference_annotated.jpg", "metadata": "0000_golden_reference.json"},
            "image_hashes": {"source_sha256": sha(png), "canonical_sha256": sha(png), "annotated_sha256": sha(b"annotation")},
            "perception": perc, "original_perception": original if original is not None else copy.deepcopy(perc),
            "corrections": corrections or [], "coordinate_conventions": perc.get("coordinates", {}),
            "processing_warnings": perc.get("issues", []), "provider": perc.get("provider", {}), "metrics": perc.get("metrics", {})}


def inspection_envelope(ref_meta: dict, ref_bytes: bytes, perc: dict, png: bytes, *, original: dict | None = None,
                        corrections: list | None = None, attempt: int = 1, panel_id: str = "PNL-001",
                        inspection_id: str | None = None) -> dict:
    return {"metadata_schema_version": "panelsight.inspection.v1", "inspection_id": inspection_id or str(uuid.uuid4()),
            "project": dict(id=ref_meta["project"]["id"], name=ref_meta["project"]["name"]), "panel_id": panel_id,
            "device_class": {"name": ref_meta["device_class"]["name"]},
            "golden_reference": {"id": ref_meta["golden_reference_id"], "version": ref_meta["version"],
                                 "metadata_sha256": sha(ref_bytes), "image_sha256": ref_meta["image_hashes"]["canonical_sha256"]},
            "associate_name": "Synthetic Associate", "attempt": attempt, "submitted_at": "2026-12-16T00:00:00+00:00",
            "processing_status": perc["status"], "comparison_status": "PENDING_COMPARISON",
            "filenames": {}, "image_hashes": {"source_sha256": sha(png), "canonical_sha256": sha(png), "annotated_sha256": sha(b"a")},
            "crop_box": {}, "original_perception": original if original is not None else copy.deepcopy(perc),
            "perception": perc, "corrections": corrections or [],
            "review_information": {"associate_confirmed": True, "revision": 1},
            "processing_warnings": perc.get("issues", []), "coordinate_conventions": perc.get("coordinates", {}),
            "provider": perc.get("provider", {}), "metrics": perc.get("metrics", {})}


@dataclass
class Case:
    golden_reference: bytes
    inspection: bytes
    reference_image: bytes
    inspection_image: bytes
    ref_meta: dict
    insp_meta: dict
    insp_rgb: np.ndarray = field(repr=False, default=None)

    def args(self) -> tuple:
        return (self.golden_reference, self.inspection, self.reference_image, self.inspection_image)


def make_case(ref_spec: Spec | None = None, insp_spec: Spec | None = None, *, transform: np.ndarray | None = None,
              out_size: tuple[int, int] | None = None, ref_edit: Callable[[dict], None] | None = None,
              insp_edit: Callable[[dict], None] | None = None, insp_original_edit: Callable[[dict], None] | None = None,
              insp_corrections: list | None = None, ref_corrections: list | None = None,
              ref_original_edit: Callable[[dict], None] | None = None, image_edit: Callable[[np.ndarray], np.ndarray] | None = None,
              attempt: int = 1, inspection_id: str | None = None, seed: int = 7) -> Case:
    """Build a complete, hash-consistent reference/inspection pair.

    insp_edit mutates the reviewed inspection perception; insp_original_edit mutates the
    original AI perception (defaults to a copy of the reviewed perception before insp_edit
    is applied if neither is given, i.e. no corrections).
    """
    ref_spec = ref_spec or default_spec()
    insp_spec = insp_spec or copy.deepcopy(ref_spec)
    ref_rgb = render(ref_spec, seed)
    ref_png = png_bytes(ref_rgb)
    ref_p = perception(scene_boxes(ref_spec), sha(ref_png), BASE_W, BASE_H, device_name=ref_spec.device_name,
                       device_id=ref_spec.device_id, inspection_id="r" * 32)
    ref_o = copy.deepcopy(ref_p)
    if ref_original_edit:
        ref_original_edit(ref_o)
    if ref_edit:
        ref_edit(ref_p)
    ref_meta = reference_envelope(ref_p, ref_png, original=ref_o, corrections=ref_corrections)
    ref_bytes = dumps(ref_meta)

    H = transform if transform is not None else np.eye(3)
    size = out_size or (BASE_W, BASE_H)
    insp_rgb = warp(render(insp_spec, seed), H, size) if transform is not None or out_size else render(insp_spec, seed)
    if image_edit:
        insp_rgb = image_edit(insp_rgb)
    insp_png = png_bytes(insp_rgb)
    base = scene_boxes(insp_spec)
    w, h = size
    tb = {"device": to_px(project(H, base["device"]), w, h), "device_id": to_px(project(H, base["device_id"]), w, h),
          "upper": [(t, to_px(project(H, b), w, h)) for t, b in base["upper"]],
          "lower": [(t, to_px(project(H, b), w, h)) for t, b in base["lower"]]}
    tb["upper"] = [(t, b) for t, b in tb["upper"] if b]
    tb["lower"] = [(t, b) for t, b in tb["lower"] if b]
    insp_p = perception(tb, sha(insp_png), w, h, device_name=insp_spec.device_name, device_id=insp_spec.device_id,
                        inspection_id="i" * 32)
    insp_o = copy.deepcopy(insp_p)
    if insp_original_edit:
        insp_original_edit(insp_o)
    if insp_edit:
        insp_edit(insp_p)
    insp_meta = inspection_envelope(ref_meta, ref_bytes, insp_p, insp_png, original=insp_o, corrections=insp_corrections,
                                    attempt=attempt, inspection_id=inspection_id or "44444444-4444-4444-8444-444444444444")
    return Case(ref_bytes, dumps(insp_meta), ref_png, insp_png, ref_meta, insp_meta, insp_rgb)


def obs(perc: dict, obs_id: str) -> dict:
    for item in ([perc["device"]] if perc.get("device") else []) + ([perc["device_id"]] if perc.get("device_id") else []) + \
            perc["upper"] + perc["lower"] + perc["unassigned"]:
        if item["obs_id"] == obs_id:
            return item
    raise KeyError(obs_id)
