"""Synthetic, offline evidence builders for Phase 4 tests and examples.

PerceptionV2 records are constructed directly against the committed contract and then
processed by the real Phase 2 spatial engine and terminal slot generator. Images are
deterministic PNG renderings, so every image hash is real. OCR texts are illustrative.
No ABBY request is made.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np
from PIL import Image

from inspection_engine.coordinates import pixels_to_ai
from inspection_engine.schemas import ImageInfo, ProcessingStatus, ProviderInfo
from inspection_engine.v2_schemas import PerceptionV2
from spatial_engine import analyze_spatial, generate_terminal_slot_model

from .attestations import create_absence_attestation

EVIDENCE = {"terminal_block": "separator_or_marker", "mcb": "integrated_poles", "fuse": "independent_holder"}


@dataclass(frozen=True)
class FerruleSpec:
    text: str | None
    box: tuple[int, int, int, int]
    status: str = "ok"
    corrected_text: str | None = None   # reviewed OCR (creates an audited correction)
    issues: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeviceSpec:
    device_type: str
    box: tuple[int, int, int, int]
    label: str | None = "X1"
    label_state: str = "present"        # present | absent | not_visible | unreadable
    upper: tuple[FerruleSpec, ...] = ()
    lower: tuple[FerruleSpec, ...] = ()
    rows: tuple[str, str] | None = None
    partial: bool = False
    fraction: float = 1.0
    boundary: str = "clear"
    issues: tuple[str, ...] = ()
    upper_positions: int | None = None
    lower_positions: int | None = None
    capacity: int = 1


def ferrules(x0: int, x1: int, n: int, y0: int, y1: int, texts: Sequence[str | None], *, margin: int = 8,
             skip: Sequence[int] = ()) -> tuple[FerruleSpec, ...]:
    pitch = (x1 - x0) / n
    out = []
    for i, text in enumerate(texts):
        if i in skip or text is None:
            continue
        out.append(FerruleSpec(text, (int(x0 + pitch * i + margin), y0, int(x0 + pitch * (i + 1) - margin), y1)))
    return tuple(out)


def _label_box(box):
    x0, y0, x1, y1 = box
    return (int(x0 + (x1 - x0) * 0.25), int(y0 + (y1 - y0) * 0.4), int(x0 + (x1 - x0) * 0.75), int(y0 + (y1 - y0) * 0.55))


def render(devices: Sequence[DeviceSpec], width: int, height: int, seed_text: str) -> bytes:
    img = np.full((height, width, 3), 96, np.uint8)
    for d in devices:
        x0, y0, x1, y1 = d.box
        img[max(0, y0):min(height, y1), max(0, x0):min(width, x1)] = (150, 150, 160)
        for f in (*d.upper, *d.lower):
            a, b, c, e = f.box
            img[max(0, b):min(height, e), max(0, a):min(width, c)] = (245, 245, 235)
    # A deterministic signature row keeps distinct scenarios from sharing image hashes.
    digest = hashlib.sha256(seed_text.encode()).digest()
    img[0, :min(width, 32)] = np.frombuffer(digest, np.uint8)[:min(width, 32), None]
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def _box(box, w, h):
    px = [int(v) for v in box]
    return {"box_px": px, "box_ai": [float(v) for v in pixels_to_ai(px, w, h)], "box_valid": True}


def _nobox():
    return {"box_px": None, "box_ai": None, "box_valid": False}


def build_perception(devices: Sequence[DeviceSpec], *, width: int, height: int, inspection_id: str, image_sha: str,
                     name: str = "crop.png", unassigned: Sequence[FerruleSpec] = (), reviewed: bool = False,
                     quality: dict | None = None) -> dict:
    full, partial = [], []
    for k, d in enumerate(devices, 1):
        did = f"D{k:02d}"
        path = f"devices[{k - 1}]"

        def obs(kind, oid, spec_text, status, box, row=None, extra=None, issues=(), primary_status=None):
            data = {"obs_id": oid, "kind": kind, "parent_device_id": did, "candidate_parent_device_id": None, "row": row,
                    "association": "provider_observed", "text": spec_text, "status": status, "candidates": [],
                    "label_visibility": None, "expected_area": None, "absence_evidence": False,
                    "provenance": {"source": "primary_extraction", "source_path": f"{path}.{oid}"},
                    "issues": list(issues), "needs_review": (primary_status or status) != "ok" or bool(issues),
                    **(_box(box, width, height) if box else _nobox())}
            data.update(extra or {})
            return data

        lb = _label_box(d.box)
        if d.label_state == "present":
            label = obs("device_label", f"{did}-ID", d.label, "ok", lb, extra={"label_visibility": "present", "expected_area": "visible"})
        elif d.label_state == "absent":
            label = obs("device_label", f"{did}-ID", None, "unavailable", None,
                        extra={"label_visibility": "absent", "expected_area": "visible", "absence_evidence": True})
        elif d.label_state == "not_visible":
            label = obs("device_label", f"{did}-ID", None, "occluded", None,
                        extra={"label_visibility": "not_visible", "expected_area": "not_visible"})
        else:
            label = obs("device_label", f"{did}-ID", None, "unreadable", lb,
                        extra={"label_visibility": "present", "expected_area": "visible"})
        rows = {}
        for row, specs, marker in (("upper", d.upper, "U"), ("lower", d.lower, "L")):
            items = []
            for j, f in enumerate(sorted(specs, key=lambda f: f.box[0]), 1):
                text, status = f.text, f.status
                if reviewed and f.corrected_text is not None:
                    text, status = f.corrected_text, "ok"
                items.append(obs("ferrule", f"{did}-{marker}{j:02d}", text, status, f.box, row=row, issues=f.issues,
                                 primary_status=f.status))
            rows[row] = items
        states = d.rows or ("present" if d.upper else "empty", "present" if d.lower else "empty")
        device = {"obs_id": did, "device_type": d.device_type, "registered_device_name": None,
                  "visibility": {"estimated_fraction": d.fraction, "status": "partial" if d.partial or d.fraction < 1 else "visible",
                                 "method": "model_estimate", "calibrated": False},
                  "boundary": d.boundary, "boundary_evidence": EVIDENCE.get(d.device_type, "uncertain"),
                  "device": _box(d.box, width, height), "device_id": label, "upper": rows["upper"], "lower": rows["lower"],
                  "unassigned": [], "rows": {"upper": states[0], "lower": states[1]}, "issues": list(d.issues),
                  "needs_review": False, "source_path": path}
        (partial if d.partial else full).append(device)
    glob = []
    for j, f in enumerate(unassigned, 1):
        glob.append({"obs_id": f"G{j:02d}", "kind": "ferrule", "parent_device_id": None, "candidate_parent_device_id": None,
                     "row": "unassigned", "association": "unassigned", "text": f.text, "status": f.status, "candidates": [],
                     "label_visibility": None, "expected_area": None, "absence_evidence": False,
                     "provenance": {"source": "primary_extraction", "source_path": f"unassigned[{j - 1}]"},
                     "issues": ["UNASSIGNED"], "needs_review": True, **_box(f.box, width, height)})
    p = PerceptionV2(inspection_id=inspection_id, timestamp="2026-01-01T00:00:00.000+00:00", status=ProcessingStatus.COMPLETE,
                     image=ImageInfo(name=name, sha256=image_sha, original_width=width, original_height=height),
                     provider=ProviderInfo(model="offline-fixture", endpoint_path="/none", prompt_version="hierarchical.v1"),
                     device_count=len(full), devices=full, partial_devices=partial, unassigned=glob,
                     **({"image_quality": quality} if quality else {}))
    return PerceptionV2.model_validate(p.model_dump(mode="json")).model_dump(mode="json")


def corrections_for(devices: Sequence[DeviceSpec], original: dict) -> list[dict]:
    out = []
    obs = {o["obs_id"]: o for d in [*original["devices"], *original["partial_devices"]] for o in [*d["upper"], *d["lower"]]}
    for k, d in enumerate(devices, 1):
        for marker, specs in (("U", d.upper), ("L", d.lower)):
            for j, f in enumerate(sorted(specs, key=lambda f: f.box[0]), 1):
                if f.corrected_text is not None:
                    oid = f"D{k:02d}-{marker}{j:02d}"
                    out.append({"obs_id": oid, "field": "text", "before": obs[oid]["text"], "after": f.corrected_text})
                    if obs[oid]["status"] != "ok":
                        out.append({"obs_id": oid, "field": "status", "before": obs[oid]["status"], "after": "ok"})
    return out


def admin_definitions(devices: Sequence[DeviceSpec], *, inset: float = 0.02) -> list[dict]:
    defs = []
    for k, d in enumerate(devices, 1):
        if d.partial:
            continue
        x0, _, x1, _ = d.box
        for row, specs, n in (("upper", d.upper, d.upper_positions), ("lower", d.lower, d.lower_positions)):
            n = len(specs) if n is None else n
            terminals = []
            for i in range(n):
                a, b = i / n + inset, (i + 1) / n - inset
                count = sum(1 for f in specs if a <= (((f.box[0] + f.box[2]) / 2) - x0) / (x1 - x0) <= b)
                terminals.append({"start": round(a, 6), "end": round(b, 6), "capacity": max(d.capacity, count),
                                  "expected_ferrule_count": count})
            defs.append({"reference_device_obs_id": f"D{k:02d}", "row": row, "terminals": terminals,
                         "confirmed_by": "admin@example.invalid", "confirmed_at": "2026-01-01T00:00:00Z"})
    return defs


def transform_devices(devices: Sequence[DeviceSpec], *, scale: float = 1.0, dx: float = 0.0, dy: float = 0.0,
                      angle_deg: float = 0.0, centre: tuple[float, float] = (0.0, 0.0)) -> list[DeviceSpec]:
    """Similarity transform of box centres (sizes scaled, boxes stay axis-aligned)."""
    t = math.radians(angle_deg)
    c, s = math.cos(t), math.sin(t)

    def tb(box):
        cx, cy = (box[0] + box[2]) / 2 - centre[0], (box[1] + box[3]) / 2 - centre[1]
        nx, ny = scale * (c * cx - s * cy) + centre[0] + dx, scale * (s * cx + c * cy) + centre[1] + dy
        hw, hh = scale * (box[2] - box[0]) / 2, scale * (box[3] - box[1]) / 2
        return (int(round(nx - hw)), int(round(ny - hh)), int(round(nx + hw)), int(round(ny + hh)))

    return [replace(d, box=tb(d.box), upper=tuple(replace(f, box=tb(f.box)) for f in d.upper),
                    lower=tuple(replace(f, box=tb(f.box)) for f in d.lower)) for d in devices]


@dataclass
class Case:
    kwargs: dict
    reference_meta: dict
    inspection_meta: dict
    reference_spatial: object
    inspection_spatial: object
    slot_model: object
    inspection_image: bytes
    signature: object = None

    def attest(self, kind: str, target_id: str, region_px, **overrides):
        fields = dict(kind=kind, target_id=target_id, inspection_id=self.inspection_meta["inspection_id"],
                      inspection_image_sha256=self.inspection_meta["image_hashes"]["canonical_sha256"],
                      inspection_perception_sha256=self.inspection_spatial.source.perception_sha256,
                      reference_id=self.reference_meta["golden_reference_id"],
                      reference_version=str(self.reference_meta["version"]),
                      reference_model_sha256=self.slot_model.model_sha256, region_px=tuple(int(v) for v in region_px),
                      verified_by="admin@example.invalid", verified_at="2026-01-02T00:00:00Z")
        fields.update(overrides)
        return create_absence_attestation(**fields)


def build_case(reference: Sequence[DeviceSpec], inspection: Sequence[DeviceSpec], *, ref_size=(1000, 1000),
               insp_size=(1000, 1000), admin: bool = True, inspection_orientations: dict | None = None,
               inspection_unassigned: Sequence[FerruleSpec] = (), reference_version: int = 1,
               bound_version: int | None = None, slot_model_version: str | None = None, tag: str = "case",
               inspection_quality: dict | None = None) -> Case:
    rw, rh = ref_size
    iw, ih = insp_size
    ref_png, insp_png = render(reference, rw, rh, "ref" + tag), render(inspection, iw, ih, "insp" + tag)
    ref_sha, insp_sha = hashlib.sha256(ref_png).hexdigest(), hashlib.sha256(insp_png).hexdigest()
    ref_orig = build_perception(reference, width=rw, height=rh, inspection_id="REF-RUN", image_sha=ref_sha, name="reference.png")
    ref_rev = build_perception(reference, width=rw, height=rh, inspection_id="REF-RUN", image_sha=ref_sha, name="reference.png", reviewed=True)
    insp_orig = build_perception(inspection, width=iw, height=ih, inspection_id="INSP-RUN", image_sha=insp_sha,
                                 name="inspection.png", unassigned=inspection_unassigned, quality=inspection_quality)
    insp_rev = build_perception(inspection, width=iw, height=ih, inspection_id="INSP-RUN", image_sha=insp_sha,
                                name="inspection.png", unassigned=inspection_unassigned, reviewed=True,
                                quality=inspection_quality)
    ref_spatial = analyze_spatial(ref_orig)
    insp_spatial = analyze_spatial(insp_orig, orientations=inspection_orientations)
    model = generate_terminal_slot_model(ref_orig, ref_spatial, reference_id="GR-0001",
                                         reference_version=slot_model_version or str(reference_version),
                                         admin_definitions=admin_definitions(reference) if admin else ())
    ref_meta = {"metadata_schema_version": "panelsight.golden_reference.v2", "golden_reference_id": "GR-0001",
                "version": reference_version, "project": {"id": "PRJ-1"}, "device_class": {"name": "Panel-A"},
                "image_hashes": {"canonical_sha256": ref_sha}, "perception": ref_rev, "original_perception": ref_orig,
                "corrections": corrections_for(reference, ref_orig)}
    ref_bytes = json.dumps(ref_meta, sort_keys=True).encode()
    insp_meta = {"metadata_schema_version": "panelsight.inspection.v2", "inspection_id": "INS-0001",
                 "golden_reference": {"id": "GR-0001", "version": bound_version or reference_version,
                                      "metadata_sha256": hashlib.sha256(ref_bytes).hexdigest(), "image_sha256": ref_sha},
                 "project": {"id": "PRJ-1"}, "device_class": {"name": "Panel-A"},
                 "image_hashes": {"canonical_sha256": insp_sha}, "perception": insp_rev, "original_perception": insp_orig,
                 "corrections": corrections_for(inspection, insp_orig), "processing_status": insp_rev["status"]}
    kwargs = dict(golden_reference=ref_bytes, inspection=json.dumps(insp_meta).encode(), reference_image=ref_png,
                  inspection_image=insp_png, reference_spatial=ref_spatial, inspection_spatial=insp_spatial,
                  slot_model=model)
    return Case(kwargs, ref_meta, insp_meta, ref_spatial, insp_spatial, model, insp_png)


def terminal_group(x0: int, x1: int, label: str, texts_up, texts_lo=(), *, y0=300, y1=600, device_type="terminal_block",
                   skip_up=(), skip_lo=(), **kw) -> DeviceSpec:
    """A terminal block group with equally pitched positions. texts_lo=() means no lower row."""
    n_up = len(texts_up)
    texts_lo = list(texts_lo)
    return DeviceSpec(device_type, (x0, y0, x1, y1), label,
                      upper=ferrules(x0, x1, n_up, y0 - 70, y0 - 10, texts_up, skip=skip_up),
                      lower=ferrules(x0, x1, len(texts_lo), y1 + 10, y1 + 70, texts_lo, skip=skip_lo) if texts_lo else (),
                      upper_positions=kw.pop("upper_positions", n_up),
                      lower_positions=kw.pop("lower_positions", len(texts_lo) if texts_lo else 0), **kw)


# ---------------------------------------------------------------- Phase 5 helpers
def approval_for(devices: Sequence[DeviceSpec], *, ownership=(), approved_by="admin@example.invalid") -> dict:
    rows = []
    for k, d in enumerate(devices, 1):
        if d.partial:
            continue
        for row, specs in (("upper", d.upper), ("lower", d.lower)):
            rows.append({"device_obs_id": f"D{k:02d}", "row": row, "completeness": "complete" if specs else "empty"})
    return {"approved_by": approved_by, "approved_at": "2026-01-01T00:00:00Z", "rows": rows,
            "ownership_decisions": list(ownership)}


def with_signature(case: "Case", reference: Sequence[DeviceSpec], *, ownership=(), bind=True, wiring_config=None,
                   calibration=None) -> "Case":
    """Seal an approved wiring signature for the case reference and bind the inspection to it."""
    from .signature import build_wiring_signature
    meta = case.reference_meta
    sig = build_wiring_signature(reviewed_perception=meta["perception"], original_perception=meta["original_perception"],
                                 corrections=meta["corrections"], spatial=case.reference_spatial, slot_model=case.slot_model,
                                 reference_id=meta["golden_reference_id"], reference_version=meta["version"],
                                 approval=approval_for(reference, ownership=ownership), wiring_config=wiring_config,
                                 calibration=calibration)
    insp = dict(case.inspection_meta)
    if bind:
        insp["golden_reference"] = {**insp["golden_reference"], "wiring_signature_sha256": sig.signature_sha256}
    case.inspection_meta = insp
    case.kwargs = {**case.kwargs, "inspection": json.dumps(insp).encode(), "wiring_signature": sig}
    case.signature = sig
    return case


def jitter_devices(devices: Sequence[DeviceSpec], seed: int, *, du_px: float = 3.0, dv_px: float = 4.0) -> list[DeviceSpec]:
    """Deterministic small ferrule displacement (normal sleeve and cable movement)."""
    import random
    rng = random.Random(seed)

    def move(f):
        dx, dy = rng.uniform(-du_px, du_px), rng.uniform(-dv_px, dv_px)
        a, b, c, e = f.box
        return replace(f, box=(int(round(a + dx)), int(round(b + dy)), int(round(c + dx)), int(round(e + dy))))
    return [replace(d, upper=tuple(move(f) for f in d.upper), lower=tuple(move(f) for f in d.lower)) for d in devices]
