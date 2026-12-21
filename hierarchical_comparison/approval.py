"""Module I - Golden Reference wiring approval support (Django-free).

``wiring_proposal`` pre-populates the configuration for submission:
devices, labels, ordered upper/lower sequences, proposed counts and completeness, the
proposed tolerance regions (reference image pixels) and the explicit decisions that are
still required (unresolved OCR, labels, ferrule ownership, excluded devices). The submission
action approves the displayed configuration and the server records the approver and time.
"""
from __future__ import annotations

from typing import Any, Mapping

from inspection_engine.v2_labels import label_assessment
from spatial_engine.engine import coerce_perception
from spatial_engine.geometry import DeviceFrame, center, r6
from spatial_engine.schemas import SpatialEvidence
from spatial_engine.slot_schemas import TerminalSlotModel

from .signature import Approval, _stack_groups, reference_owner
from .tolerance import group_tolerances
from .wiring_config import load_wiring_config


def wiring_proposal(reviewed_perception: Mapping, spatial: Any, slot_model: Any, *, wiring_config: Any = None) -> dict:
    cfg = load_wiring_config(wiring_config).tolerance
    p = coerce_perception(dict(reviewed_perception))
    sp = spatial if isinstance(spatial, SpatialEvidence) else SpatialEvidence.model_validate(spatial)
    model = slot_model if isinstance(slot_model, TerminalSlotModel) else TerminalSlotModel.model_validate(slot_model)
    obs = {o.obs_id: o for o in p.observations()}
    devices = {d.obs_id: d for d in [*p.devices, *p.partial_devices]}
    partial = {d.obs_id for d in p.partial_devices}
    modelled = {d.reference_device_obs_id for d in model.devices}
    blocking, ownership = [], []
    members: dict[tuple[str, str], list] = {}
    for a in sp.associations:
        owner = reference_owner(a, obs[a.obs_id], modelled, allow_provider_grouping=True)
        if owner:
            device_id, row, _ = owner
            members.setdefault((device_id, row), []).append(a)
            continue
        related = {a.best_device_obs_id, a.provider_parent_device_id, *a.candidate_parent_device_ids} - {None}
        if related & modelled:
            ownership.append({"obs_id": a.obs_id, "text": obs[a.obs_id].text, "status": a.status.value,
                              "box_px": obs[a.obs_id].box_px,
                              "candidates": [{"device_obs_id": c.device_obs_id, "row": c.row} for c in a.candidates
                                             if c.passed_gates and c.device_obs_id in modelled]})
        else:
            blocking.append(f"Ferrule {a.obs_id} has no confirmed device row; recapture the reference.")
    out = []
    for md in model.devices:
        dev = devices[md.reference_device_obs_id]
        frame = DeviceFrame.from_box(md.box_px, md.frame_angle_deg)
        state = label_assessment(dev, partial=dev.obs_id in partial)
        label = {"text": dev.device_id.text if state is None else None,
                 "state": "present" if state is None else "unresolved"}
        if state in ("review", "missing"):
            blocking.append(f"Resolve the required device identification label of {md.reference_device_key}.")
        rows = []
        for row in ("upper", "lower"):
            items = []
            for a in members.get((md.reference_device_obs_id, row), []):
                o = obs[a.obs_id]
                rel = frame.to_rel_box(o.box_px)
                u, v = frame.to_rel_point(*center(o.box_px))
                items.append({"obs_id": o.obs_id, "text": o.text, "status": o.status, "u": u, "v": v, "rel": rel,
                              "w": rel[2] - rel[0], "h": rel[3] - rel[1], "box_px": o.box_px})
                if o.status != "ok" or not (o.text or "").strip():
                    blocking.append(f"Resolve the OCR of ferrule {o.obs_id} on {md.reference_device_key} {row}.")
            groups = _stack_groups(items, cfg.stack_merge_fraction)
            tols = group_tolerances([sum(i["u"] for i in g) / len(g) for g in groups],
                                    [sum(i["w"] for i in g) / len(g) for g in groups],
                                    [sum(i["h"] for i in g) / len(g) for g in groups], cfg)
            sequence = []
            for gi, (g, t) in enumerate(zip(groups, tols), 1):
                for i in g:
                    region = frame.from_rel_box([i["u"] - t.tol_u, i["v"] - t.tol_v, i["u"] + t.tol_u, i["v"] + t.tol_v])
                    sequence.append({"position": gi, "obs_id": i["obs_id"], "text": i["text"], "status": i["status"],
                                     "u": r6(i["u"]), "v": r6(i["v"]), "tol_u": t.tol_u, "tol_v": t.tol_v,
                                     "tolerance_region_px": [int(round(x)) for x in region], "box_px": i["box_px"],
                                     "shared_position": len(g) > 1})
            rm = getattr(md, row)
            visibility = getattr(dev.rows, row)
            completeness = ("complete" if items and visibility == "present" else
                            "empty" if not items and not getattr(dev, row) and visibility == "empty" else None)
            if completeness is None:
                blocking.append(f"Resolve the {row} row visibility and ferrule evidence of {md.reference_device_key}.")
            rows.append({"row": row, "count": len(items), "positions": len(groups),
                         "proposed_completeness": completeness,
                         "reference_row_visibility": visibility, "sequence": sequence,
                         "terminal_basis": {"administrator": "admin_confirmed",
                                            "verified_geometry": "geometry_verified"}.get(rm.slot_source, "none"),
                         "needs_attention": getattr(dev.rows, row) not in ("present", "empty")})
        out.append({"device_key": md.reference_device_key, "device_obs_id": md.reference_device_obs_id,
                    "device_type": md.device_type, "box_px": md.box_px, "label": label, "rows": rows})
    for e in model.excluded_devices:
        blocking.append(f"Device {e.reference_device_obs_id} is excluded ({', '.join(e.reasons)}); recapture the reference.")
    for item in ownership:
        if not item["candidates"]:
            blocking.append(f"Ferrule {item['obs_id']} has no plausible device row; recapture the reference.")
    return {"devices": out, "ownership_required": ownership, "blocking": sorted(dict.fromkeys(blocking)),
            "ready": not blocking and not ownership}


def approval_from_image_review(payload: Mapping, proposal: Mapping, *, approved_by: str, approved_at: str,
                               allow_unresolved: bool = False) -> Approval:
    """Approve one reviewed image using the server's bound wiring proposal."""
    data = payload.get("wiring_approval") if isinstance(payload, Mapping) else None
    if not isinstance(data, Mapping) or data.get("image_reviewed") is not True:
        raise ValueError("Review the reference image before submitting.")
    if set(data) - {"token", "image_reviewed", "ownership_decisions"}:
        raise ValueError("Unexpected wiring review fields.")
    if allow_unresolved and data.get("ownership_decisions"):
        raise ValueError("Individual ferrule ownership decisions are not part of image review.")
    rows = []
    for device in proposal["devices"]:
        for row in device["rows"]:
            visibility = row["reference_row_visibility"]
            if allow_unresolved and row["proposed_completeness"] is None:
                completeness = "unresolved"
            elif visibility == "present":
                completeness = "complete"
            elif visibility == "empty" and row["proposed_completeness"] == "empty":
                completeness = "empty"
            elif allow_unresolved:
                completeness = "unresolved"
            else:
                raise ValueError(f"Resolve the {row['row']} row visibility and ferrule evidence of {device['device_key']} before submission.")
            rows.append({"device_obs_id": device["device_obs_id"], "row": row["row"], "completeness": completeness})
    return approval_from_payload({"wiring_approval": {"rows": rows, "ownership_decisions": data.get("ownership_decisions", [])}},
                                 approved_by=approved_by, approved_at=approved_at)


def approval_from_payload(payload: Mapping, *, approved_by: str, approved_at: str) -> Approval:
    """Validate the submitted configuration. The server records the approver and time."""
    data = payload.get("wiring_approval") if isinstance(payload, Mapping) else None
    if not isinstance(data, Mapping):
        raise ValueError("Wiring configuration data is missing. Reload the reference and submit again.")
    if "confirmed" in data and data["confirmed"] is not True:
        raise ValueError("Wiring approval was declined.")
    rows, decisions = data.get("rows"), data.get("ownership_decisions", [])
    if not isinstance(rows, list) or not isinstance(decisions, list) or len(rows) > 512 or len(decisions) > 512:
        raise ValueError("Wiring approval rows and decisions must be bounded lists.")
    return Approval(approved_by=approved_by, approved_at=approved_at, rows=tuple(rows),
                    ownership_decisions=tuple(decisions))
