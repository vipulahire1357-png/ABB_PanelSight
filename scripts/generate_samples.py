"""Generate SYNTHETIC demonstration panel images and simulated ground-truth sidecars.

These images are drawn programmatically. They contain no ABB product imagery or confidential data and
exist only to demonstrate and test the workflow offline. Run:  python scripts/generate_samples.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sample_images"

UPPER = [("L1", "-BAR1-L1"), ("L2", "-BAR1-L2"), ("L3", "-BAR1-L3")]          # reading order right_to_left
LOWER = ["-BAR1-15", "-BAR1-18", "-BAR1-14", "-BAR1-11"]                    # reading order right_to_left
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _text_center(img, text, cx, cy, scale, color, thick=2):
    (tw, th), _ = cv2.getTextSize(text, FONT, scale, thick)
    cv2.putText(img, text, (int(cx - tw / 2), int(cy + th / 2)), FONT, scale, color, thick, cv2.LINE_AA)


def _ferrule(img, cx, cy, text, w=150, h=40):
    b = [cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2]
    cv2.rectangle(img, (b[0], b[1]), (b[2], b[3]), (246, 246, 240), -1)
    cv2.rectangle(img, (b[0], b[1]), (b[2], b[3]), (200, 200, 195), 1)
    _text_center(img, text, cx, cy, 0.62, (15, 15, 15), 2)
    return b


def render(upper, lower, seed=0, glare_lower_index=None, drop_lower_index=None, device_marking="VMR",
           device_id="-BAR1"):
    rng = np.random.default_rng(seed)
    img = np.full((1200, 1600, 3), (42, 44, 48), np.uint8)
    img = np.clip(img.astype(np.int16) + rng.integers(-6, 7, img.shape), 0, 255).astype(np.uint8)
    items = []
    body = [300, 140, 1300, 1060]
    cv2.rectangle(img, (body[0], body[1]), (body[2], body[3]), (176, 179, 182), -1)
    _text_center(img, device_marking, 420, 200, 1.4, (40, 40, 40), 3)
    items.append({"kind": "device", "bbox": body, "text": device_marking, "readable": True, "orientation": "UPRIGHT"})
    idb = [700, 175, 900, 225]
    cv2.rectangle(img, (idb[0], idb[1]), (idb[2], idb[3]), (250, 250, 250), -1)
    _text_center(img, device_id, 800, 200, 0.9, (10, 10, 10), 2)
    items.append({"kind": "device_id_label", "bbox": idb, "text": device_id, "readable": True, "orientation": "UPRIGHT"})
    # upper row: positions right_to_left at x = 1000, 800, 600
    for (term, label), cx in zip(upper, (1000, 800, 600)):
        _text_center(img, term, cx, 330, 0.9, (30, 30, 30), 2)                 # terminal marking on device body
        cv2.rectangle(img, (cx - 30, 350), (cx + 30, 372), (90, 90, 90), -1)   # terminal screw block
        cv2.line(img, (cx, 420), (cx, 560), (30, 30, 30), 10)                  # wire
        b = _ferrule(img, cx, 400, label)
        items.append({"kind": "ferrule", "bbox": b, "text": label, "terminal_label": term, "readable": True,
                      "orientation": "UPRIGHT", "row": "upper"})
    # lower row: right_to_left at x = 1100, 900, 700, 500
    for k, (label, cx) in enumerate(zip(lower, (1100, 900, 700, 500))):
        if k == drop_lower_index:
            continue
        cv2.rectangle(img, (cx - 30, 770), (cx + 30, 792), (90, 90, 90), -1)
        cv2.line(img, (cx, 840), (cx, 980), (30, 30, 30), 10)
        b = _ferrule(img, cx, 820, label)
        readable = True
        if k == glare_lower_index:
            overlay = img.copy()
            cv2.ellipse(overlay, (cx + 10, 820), (60, 18), 0, 0, 360, (255, 255, 255), -1)
            img = cv2.addWeighted(overlay, 0.92, img, 0.08, 0)
            readable = False
        items.append({"kind": "ferrule", "bbox": b, "text": label, "terminal_label": None, "readable": readable,
                      "issue": "GLARE" if not readable else None, "orientation": "UPRIGHT", "row": "lower"})
    return img, items


SCENARIOS = {
    "panel_pass": dict(upper=UPPER, lower=LOWER, seed=1),
    "panel_mismatch": dict(upper=[("L1", "-BAR1-L1"), ("L2", "-BAR1-L3"), ("L3", "-BAR1-L2")],
                           lower=["-BAR1-15", "-BAR1-14", "-BAR1-18", "-BAR1-11"], seed=2),
    "panel_glare": dict(upper=UPPER, lower=LOWER, seed=3, glare_lower_index=2),
    "panel_missing_ferrule": dict(upper=UPPER, lower=LOWER, seed=4, drop_lower_index=3),
    "panel_wrong_device_id": dict(upper=UPPER, lower=LOWER, seed=5, device_id="-BAR2"),
}


def main(out: Path = OUT) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, kw in SCENARIOS.items():
        img, items = render(**kw)
        p = out / f"{name}.png"
        cv2.imwrite(str(p), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        (out / f"{name}.truth.json").write_text(json.dumps({
            "simulated_ground_truth": True,
            "note": "Synthetic demonstration image. Ground truth is used ONLY by the mock provider and tests.",
            "items": items}, indent=2), encoding="utf-8")
        written.append(p)
    return written


if __name__ == "__main__":
    for p in main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT):
        print("wrote", p)
