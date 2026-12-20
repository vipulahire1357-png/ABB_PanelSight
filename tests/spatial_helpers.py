"""Synthetic PerceptionV2 builders for Phase 2 tests.

Evidence is produced through the committed Phase 1 normalizer (process_hierarchy), so
every fixture satisfies the real panelsight.perception.v2 invariants. The default image
is 1000 x 1000 px, so provider 0-1000 coordinates equal pixel coordinates.
OCR texts are illustrative only.
"""
from __future__ import annotations

import copy

from inspection_engine.coordinates import pixels_to_ai
from inspection_engine.schemas import ImageInfo, ProviderInfo
from inspection_engine.v2_processing import process_hierarchy
from inspection_engine.v2_schemas import PerceptionV2

EVIDENCE = {"terminal_block": "separator_or_marker", "mcb": "integrated_poles", "fuse": "independent_holder"}


def ai(box, width=1000, height=1000):
    return [round(v, 6) for v in pixels_to_ai(box, width, height)]


def fer(text, box, status="ok"):
    return {"text": text, "box": box, "status": status, "candidates": []}


def dev(box, text="X1", type="terminal_block", upper=(), lower=(), unassigned=(), rows=None, label_box=None,
        boundary="clear", evidence=None, fraction=1.0, visibility="visible", label=True):
    x0, y0, x1, y1 = box
    lb = label_box or [x0 + (x1 - x0) * 0.25, y0 + (y1 - y0) * 0.4, x0 + (x1 - x0) * 0.75, y0 + (y1 - y0) * 0.55]
    lab = ({"text": text, "box": lb, "status": "ok", "candidates": [], "visibility": "present", "area": "visible",
            "absence_evidence": False} if label else
           {"text": None, "box": None, "status": "unavailable", "candidates": [], "visibility": "not_visible",
            "area": "not_visible", "absence_evidence": False})
    return {"type": type, "box": list(box), "fraction": fraction, "visibility": visibility, "boundary": boundary,
            "boundary_evidence": evidence or EVIDENCE.get(type, "uncertain"), "label": lab,
            "upper": [fer(*u) for u in upper], "lower": [fer(*l) for l in lower],
            "unassigned": [fer(*u) for u in unassigned],
            "rows": rows or {"upper": "present" if upper else "empty", "lower": "present" if lower else "empty"}}


def perception(*devices, unassigned=(), width=1000, height=1000, name="synthetic.png", inspection_id="synthetic"):
    """Build PerceptionV2 from pixel-space device dicts (boxes converted to provider coordinates)."""
    def conv(obs):
        obs = copy.deepcopy(obs)
        if isinstance(obs.get("box"), list) and len(obs["box"]) == 4:
            obs["box"] = ai(obs["box"], width, height)
        return obs

    raw_devices = []
    for d in devices:
        d = copy.deepcopy(d)
        d["box"] = ai(d["box"], width, height) if d["box"] else d["box"]
        d["label"] = conv(d["label"])
        for row in ("upper", "lower", "unassigned"):
            d[row] = [conv(o) for o in d[row]]
        raw_devices.append(d)
    glob = []
    for g in unassigned:
        g = conv(g)
        g.setdefault("kind", "ferrule")
        g.setdefault("row", "unassigned")
        glob.append(g)
    result = PerceptionV2(inspection_id=inspection_id, timestamp="2026-01-01T00:00:00.000+00:00",
                          provider=ProviderInfo(model="offline-fixture", endpoint_path="/none",
                                                prompt_version="hierarchical.v1"),
                          image=ImageInfo(name=name, sha256="0" * 64, original_width=width, original_height=height))
    process_hierarchy({"devices": raw_devices, "unassigned": glob, "issues": []}, result, width, height, 0.7)
    return PerceptionV2.model_validate(result.model_dump(mode="json"))


def transform_perception(p: PerceptionV2, scale: float, dx: int, dy: int, width: int, height: int) -> PerceptionV2:
    """Exact similarity transform of every canonical pixel box (scale must keep integers)."""
    data = p.model_dump(mode="json")

    def fix(b):
        if b.get("box_px"):
            b["box_px"] = [int(b["box_px"][0] * scale + dx), int(b["box_px"][1] * scale + dy),
                           int(b["box_px"][2] * scale + dx), int(b["box_px"][3] * scale + dy)]
            b["box_ai"] = pixels_to_ai(b["box_px"], width, height)

    for group in ("devices", "partial_devices"):
        for d in data[group]:
            fix(d["device"])
            fix(d["device_id"])
            for row in ("upper", "lower", "unassigned"):
                for o in d[row]:
                    fix(o)
    for o in data["unassigned"]:
        fix(o)
    data["image"]["original_width"], data["image"]["original_height"] = width, height
    return PerceptionV2.model_validate(data)


def by_obs(evidence, obs_id):
    a = evidence.association_for(obs_id)
    assert a is not None, obs_id
    return a


def three_terminal_groups():
    """Three adjacent terminal block groups (2, 2 and 6 positions), widths proportional to positions."""
    groups = [("X1", 100, 200, 2), ("X2", 200, 300, 2), ("X9", 300, 600, 6)]
    devices = []
    for text, x0, x1, n in groups:
        pitch = (x1 - x0) / n
        up = [(f"-{text}-{i + 1}", [x0 + pitch * i + 8, 230, x0 + pitch * (i + 1) - 8, 290]) for i in range(n)]
        lo = [(f"-{text}-{i + 1}", [x0 + pitch * i + 8, 610, x0 + pitch * (i + 1) - 8, 670]) for i in range(n)]
        devices.append(dev([x0, 300, x1, 600], text, upper=up, lower=lo))
    return perception(*devices)


def five_fuses():
    devices = []
    for i in range(5):
        x0 = 100 + i * 60
        devices.append(dev([x0, 300, x0 + 60, 600], f"F20{i + 1}", "fuse",
                           upper=[(f"-F20{i + 1}-1", [x0 + 12, 220, x0 + 48, 290])],
                           lower=[(f"-F20{i + 1}-2", [x0 + 12, 610, x0 + 48, 680])]))
    return perception(*devices)


def multipole_mcb():
    up = [(f"-FCM10-{2 * i + 1}", [210 + i * 100, 220, 290 + i * 100, 290]) for i in range(3)]
    lo = [(f"-FCM10-{2 * i + 2}", [210 + i * 100, 710, 290 + i * 100, 780]) for i in range(3)]
    return perception(dev([200, 300, 500, 700], "FCM10", "mcb", upper=up, lower=lo))
