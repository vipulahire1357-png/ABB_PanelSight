"""Golden Reference terminal slot generation (hierarchical: reference > device > row > slot).

Slot sources, in order of precedence per device row:
  1. administrator-confirmed definitions  -> verification_status "admin_confirmed";
  2. manually verified terminal geometry  -> "geometry_verified";
  3. accepted ferrule associations        -> "provisional" (label positions, not terminals).

Provisional clustering merges ferrules whose device-relative horizontal intervals overlap by
at least cluster_merge_overlap of the narrower interval (stacked labels / several wires at one
terminal). Overlaps between cluster_conflict_overlap and cluster_merge_overlap are flagged as
ambiguous clusters. Missing positions are never interpolated and ferrule text is never parsed.
"""
from __future__ import annotations

import statistics
from itertools import islice
from typing import Iterable, Sequence

import numpy as np

from inspection_engine.v2_schemas import PerceptionV2

from .assessment import assess_reference
from .config import SpatialConfig, load_spatial_config
from .engine import coerce_perception, require_spatial_integrity, source_ref
from .exceptions import ReferenceMismatchError, SpatialInputError
from .geometry import DeviceFrame, interval_overlap, r6
from .images import load_bound_image
from .schemas import ACCEPTED_STATUSES, AssociationStatus, Reason, SpatialEvidence
from .slot_localization import localize_ferrule
from .slot_schemas import (
    AdminSlotDefinition, DefinitionProvenance, DeviceSlotModel, ExcludedDevice, ReferenceIdentity, RowSlotModel, SlotIssue,
    SlotIssueCode as K, SpacingStats, TerminalSlot, TerminalSlotModel, VerifiedTerminalGeometry,
)
from .topology import topology_for


def _ratio(a: Sequence[float], b: Sequence[float]) -> float:
    m = min(a[1] - a[0], b[1] - b[0])
    return interval_overlap(a[0], a[1], b[0], b[1]) / m if m > 0 else 0.0


def cluster_ferrules(members: list[tuple[str, float, float, float]], merge: float, conflict: float
                     ) -> list[dict]:
    """members: (obs_id, u_center, u_min, u_max). Deterministic single-pass clustering."""
    clusters: list[dict] = []
    for obs_id, uc, u0, u1 in sorted(members, key=lambda m: (m[1], m[0])):
        if clusters:
            last = clusters[-1]
            ratio = _ratio((last["u_min"], last["u_max"]), (u0, u1))
            if ratio >= merge:
                last["ids"].append(obs_id)
                last["centres"].append(uc)
                last["u_min"], last["u_max"] = min(last["u_min"], u0), max(last["u_max"], u1)
                continue
            if ratio > conflict:
                last["ambiguous"] = True
                clusters.append({"ids": [obs_id], "centres": [uc], "u_min": u0, "u_max": u1, "ambiguous": True})
                continue
        clusters.append({"ids": [obs_id], "centres": [uc], "u_min": u0, "u_max": u1, "ambiguous": False})
    return clusters


def _spacing(centres: list[float], cv_limit: float) -> SpacingStats:
    if len(centres) < 2:
        return SpacingStats()
    pitches = [r6(b - a) for a, b in zip(centres, centres[1:])]
    mean = statistics.fmean(pitches)
    cv = statistics.pstdev(pitches) / mean if len(pitches) > 1 and mean > 0 else None
    return SpacingStats(pitches_u=pitches, mean_pitch_u=r6(mean), coefficient_of_variation=None if cv is None
                        else r6(cv), uniform=None if cv is None else cv <= cv_limit)


def _with_tolerance(intervals: list[dict], fraction: float) -> None:
    """Tolerance extends each interval by fraction*width, never beyond the midpoint of the gap to a
    neighbour. Overlapping neighbours get no extension on the shared side."""
    for i, it in enumerate(intervals):
        for other in intervals[i + 1:]:
            if interval_overlap(it["u_min"], it["u_max"], other["u_min"], other["u_max"]) > 0:
                it["overlap"] = other["overlap"] = True
    for i, it in enumerate(intervals):
        width = it["u_max"] - it["u_min"]
        if it.get("overlap"):
            it["tol"] = (it["u_min"], it["u_max"])
            continue
        lo, hi = it["u_min"] - fraction * width, it["u_max"] + fraction * width
        if i > 0:
            prev = intervals[i - 1]
            lo = max(lo, (prev["u_max"] + it["u_min"]) / 2) if prev["u_max"] <= it["u_min"] else it["u_min"]
            if prev["u_max"] > it["u_min"]:
                it["overlap"] = prev["overlap"] = True
        if i + 1 < len(intervals):
            nxt = intervals[i + 1]
            hi = min(hi, (it["u_max"] + nxt["u_min"]) / 2) if it["u_max"] <= nxt["u_min"] else it["u_max"]
        it["tol"] = (min(lo, it["u_min"]), max(hi, it["u_max"]))


def generate_terminal_slot_model(
        reference: PerceptionV2 | dict | str, spatial: SpatialEvidence, *, reference_id: str,
        reference_version: str, verified_geometry: Iterable[VerifiedTerminalGeometry | dict] = (),
        admin_definitions: Iterable[AdminSlotDefinition | dict] = (), reference_image=None,
        config: SpatialConfig | dict | None = None) -> TerminalSlotModel:
    """Generate a Golden Reference terminal slot model. Never approves the reference."""
    cfg = load_spatial_config(config)
    sc = cfg.slots
    p = coerce_perception(reference)
    spatial = require_spatial_integrity(spatial)
    if spatial.source != source_ref(p):
        raise ReferenceMismatchError("Spatial evidence was produced from different perception evidence")
    if spatial.config_sha256 != cfg.sha256():
        raise ReferenceMismatchError("Spatial evidence and slot generation configurations differ")
    if p.image is None or not p.image.sha256:
        raise ReferenceMismatchError("Reference perception requires an image hash")
    if reference_image is not None:
        load_bound_image(reference_image, p.image)
    def definitions(values, model):
        values = list(islice(values, 257))
        if len(values) > 256:
            raise SpatialInputError("Too many reference row definitions")
        return [model.model_validate(v.model_dump(mode="json") if isinstance(v, model) else v) for v in values]

    geometry = definitions(verified_geometry, VerifiedTerminalGeometry)
    admin = definitions(admin_definitions, AdminSlotDefinition)
    all_devices = {d.obs_id: d for d in [*p.devices, *p.partial_devices]}
    defs: dict[tuple[str, str, str], object] = {}
    for kind, items in (("admin", admin), ("geometry", geometry)):
        for item in items:
            if item.reference_device_obs_id not in all_devices:
                raise SpatialInputError(f"Definition references unknown device {item.reference_device_obs_id!r}")
            k = (kind, item.reference_device_obs_id, item.row)
            if k in defs:
                raise SpatialInputError(f"Duplicate {kind} definition for {k[1]} {k[2]}")
            defs[k] = item
    issues: list[SlotIssue] = []
    frames = {f.device_obs_id: f for f in spatial.frames}
    by_parent: dict[tuple[str, str], list] = {}
    provisional_by_parent: dict[tuple[str, str], list] = {}
    uncertain: dict[str, list] = {}
    for a in spatial.associations:
        if a.status in ACCEPTED_STATUSES:
            by_parent.setdefault((a.selected_parent_device_id, a.selected_row), []).append(a)
        else:
            # A visible label in a partially visible row can suggest a provisional
            # position. It never supplies a confirmed association or physical terminal.
            if (a.status == AssociationStatus.INSUFFICIENT_EVIDENCE and a.best_device_obs_id and a.best_row
                    and a.relative and Reason.ROW_VISIBILITY_UNCERTAIN in a.reasons
                    and set(a.reasons) <= {Reason.ROW_VISIBILITY_UNCERTAIN,
                                           Reason.PHASE1_UNCERTAIN_ASSOCIATION}):
                provisional_by_parent.setdefault((a.best_device_obs_id, a.best_row), []).append(a)
            for dev_id in {a.best_device_obs_id, a.provider_parent_device_id} - {None}:
                uncertain.setdefault(dev_id, []).append(a)
    devices, excluded = [], []
    for ordinal, d in enumerate([*p.devices, *p.partial_devices], 1):
        fr = frames.get(d.obs_id)
        if fr is None:
            raise SpatialInputError(f"Spatial evidence lacks a frame for device {d.obs_id}")
        if fr.eligibility != "eligible":
            excluded.append(ExcludedDevice(reference_device_obs_id=d.obs_id, reasons=list(fr.eligibility_reasons)))
            code = (K.DEVICE_BOX_INVALID if fr.eligibility == "unusable" else
                    K.PARTIAL_DEVICE_EXCLUDED if "partial_device" in fr.eligibility_reasons else
                    K.UNSUPPORTED_DEVICE_EXCLUDED)
            issues.append(SlotIssue(code=code, severity="review", message="Device excluded from the slot model: " +
                                    ", ".join(fr.eligibility_reasons), obs_ids=[d.obs_id]))
            if any(k[1] == d.obs_id for k in defs):
                issues.append(SlotIssue(code=K.DEFINITION_FOR_EXCLUDED_DEVICE, severity="review",
                                        message="Verified definition supplied for an excluded device",
                                        obs_ids=[d.obs_id]))
            continue
        key = f"{sc.slot_id_prefix}-D{ordinal:02d}"
        angle = fr.transform.angle_deg if fr.transform else 0.0
        frame = DeviceFrame.from_box(d.device.box_px, angle, fr.transform.angle_source if fr.transform else "none")
        prof = cfg.profile_for(d.device_type)
        topo = topology_for(d.device_type)
        rows = {}
        for row in ("upper", "lower"):
            accepted = by_parent.get((d.obs_id, row), [])
            provisional = provisional_by_parent.get((d.obs_id, row), [])
            rows[row] = _row_model(d, row, key, frame, prof, topo, fr, defs, accepted, provisional,
                                   [a for a in uncertain.get(d.obs_id, []) if (a.best_row or a.provider_row) == row],
                                   sc, issues, p)
        devices.append(DeviceSlotModel(
            reference_device_key=key, reference_device_obs_id=d.obs_id, device_type=d.device_type,
            topology_profile=topo.name, device_label_text=d.device_id.text, device_label_status=d.device_id.status,
            box_px=list(d.device.box_px), frame_angle_deg=r6(angle), upper=rows["upper"], lower=rows["lower"]))
        rowless = [a.obs_id for a in uncertain.get(d.obs_id, []) if (a.best_row or a.provider_row) not in
                   ("upper", "lower")]
        if rowless:
            issues.append(SlotIssue(code=K.UNCERTAIN_FERRULE_OWNERSHIP, severity="review", reference_device_key=key,
                                    message="Ferrules with unresolved ownership and row", obs_ids=sorted(rowless)))
    quality = assess_reference(p, spatial, devices, excluded, issues)
    ident = ReferenceIdentity(reference_id=reference_id, reference_version=reference_version,
                              perception_sha256=spatial.source.perception_sha256,
                              spatial_sha256=spatial.content_sha256(),
                              image_sha256=p.image.sha256 if p.image else None,
                              image_name=p.image.name if p.image else None)
    obs_ids = sorted({x.obs_id for x in p.observations()} | set(all_devices))
    model = TerminalSlotModel(config_sha256=cfg.sha256(), reference=ident, source=source_ref(p), devices=devices,
                              excluded_devices=excluded, quality=quality, observation_ids=obs_ids,
                              model_sha256="0" * 64)
    return model.model_copy(update={"model_sha256": model.content_sha256()})


def _row_model(d, row, key, frame, prof, topo, fr, defs, accepted, provisional, unresolved, sc, issues, p) -> RowSlotModel:
    state = getattr(d.rows, row)
    marker = "U" if row == "upper" else "L"
    if row == "upper":
        v_min, v_max = -prof.upper_reach, prof.row_split - prof.row_ambiguity_band
    else:
        v_min, v_max = prof.row_split + prof.row_ambiguity_band, 1 + prof.lower_reach
    visibility = ("partial" if state == "partial" or d.visibility.status == "partial" else
                  "visible" if state in ("present", "empty") else "uncertain")
    admin, geom = defs.get(("admin", d.obs_id, row)), defs.get(("geometry", d.obs_id, row))
    members = []
    for a in [*accepted, *provisional]:
        rel = a.relative.box_rel
        members.append((a.obs_id, a.relative.u, rel[0], rel[2]))
    intervals: list[dict] = []
    if admin is not None:
        source = "administrator"
        for t in sorted(admin.terminals, key=lambda t: (t.start, t.end)):
            intervals.append({"u_min": t.start, "u_max": t.end, "capacity": t.capacity,
                              "expected": t.expected_ferrule_count, "ids": [], "ambiguous": False})
    elif geom is not None:
        source = "verified_geometry"
        for t in sorted(geom.terminals, key=lambda t: (t.start, t.end)):
            if geom.coordinate_space == "pixel":
                cy = frame.y0 + frame.h / 2
                u0, u1 = frame.to_rel_point(t.start, cy)[0], frame.to_rel_point(t.end, cy)[0]
            else:
                u0, u1 = t.start, t.end
            if not (0 <= min(u0, u1) < max(u0, u1) <= 1):
                raise SpatialInputError("Verified terminal geometry must lie within its reference device")
            intervals.append({"u_min": min(u0, u1), "u_max": max(u0, u1), "capacity": None, "expected": None,
                              "ids": [], "ambiguous": False})
    elif members:
        source = "observed_ferrules"
        for c in cluster_ferrules(members, sc.cluster_merge_overlap, sc.cluster_conflict_overlap):
            intervals.append({"u_min": c["u_min"], "u_max": c["u_max"], "centre": statistics.median(c["centres"]),
                              "capacity": None, "expected": None, "ids": c["ids"], "ambiguous": c["ambiguous"]})
    else:
        source = "none"
    if source == "administrator" and any(not (0 <= t["u_min"] < t["u_max"] <= 1) for t in intervals):
        raise SpatialInputError("Administrator terminal definitions must lie within the device")
    if any(r6(t["u_min"]) >= r6(t["u_max"]) for t in intervals):
        raise SpatialInputError("Terminal interval is below the supported coordinate precision")
    intervals.sort(key=lambda t: (t.get("centre", (t["u_min"] + t["u_max"]) / 2), t["u_min"], t["u_max"]))
    if len(intervals) > topo.max_positions_per_row:
        raise SpatialInputError(f"Row {d.obs_id} {row} exceeds {topo.max_positions_per_row} terminal positions")
    _with_tolerance(intervals, sc.tolerance_fraction)
    slots = []
    for i, it in enumerate(intervals, 1):
        centre = it.get("centre", (it["u_min"] + it["u_max"]) / 2)
        centre = min(max(centre, it["u_min"]), it["u_max"])
        unc = []
        if it.get("overlap"):
            unc.append("overlapping_region")
        if it["ambiguous"]:
            unc.append("ambiguous_cluster")
        if visibility != "visible":
            unc.append("incomplete_visibility")
        if fr.reliability != "reliable":
            unc.append("unreliable_device_geometry")
        verification = {"administrator": "admin_confirmed", "verified_geometry": "geometry_verified",
                        "observed_ferrules": "provisional"}[source]
        slots.append(TerminalSlot(
            slot_id=f"{key}-{marker}{i:02d}", reference_device_key=key, reference_device_obs_id=d.obs_id, row=row,
            position_index=i, u_center=r6(centre), u_min=r6(it["u_min"]), u_max=r6(it["u_max"]),
            tolerance_u_min=r6(it["tol"][0]), tolerance_u_max=r6(it["tol"][1]), v_min=r6(v_min), v_max=r6(v_max),
            connection_region_px=[r6(v) for v in frame.from_rel_box([it["u_min"], v_min, it["u_max"], v_max])],
            expected_ferrule_obs_ids=list(it["ids"]), observed_ferrule_count=len(it["ids"]),
            expected_ferrule_count=it["expected"], capacity=it["capacity"], visibility=visibility,
            evidence_source=source, verification_status=verification,
            physical_terminal=verification != "provisional", uncertainty=unc, needs_review=bool(unc)))
    if source in ("administrator", "verified_geometry") and slots:
        assigned: dict[str, list[str]] = {s.slot_id: [] for s in slots}
        unlocalized = []
        for a in sorted(accepted, key=lambda a: a.obs_id):
            loc = localize_ferrule(slots, reference_device_key=key, row=row, ferrule_box_px=a.ferrule_box_px,
                                   device_box_px=d.device.box_px, angle_deg=frame.angle_deg, association=a,
                                   inspection_device_obs_id=d.obs_id, geometry_reliability=fr.reliability, cfg=sc)
            if loc.selected_slot_id and loc.status in ("localized", "candidate_only"):
                assigned[loc.selected_slot_id].append(a.obs_id)
            else:
                unlocalized.append(a.obs_id)
        slots = [s.model_copy(update={"expected_ferrule_obs_ids": assigned[s.slot_id],
                                      "observed_ferrule_count": len(assigned[s.slot_id])}) for s in slots]
        if unlocalized:
            issues.append(SlotIssue(code=K.UNLOCALIZED_FERRULE, severity="review", reference_device_key=key, row=row,
                                    message="Accepted ferrules could not be localized to one verified slot",
                                    obs_ids=unlocalized))
        over = [s.slot_id for s in slots if s.capacity is not None and s.observed_ferrule_count > s.capacity]
        if over:
            issues.append(SlotIssue(code=K.CAPACITY_EXCEEDED, severity="review", reference_device_key=key, row=row,
                                    message="More reference ferrules than the confirmed terminal capacity",
                                    slot_ids=over))
    centres = [s.u_center for s in slots]
    spacing = _spacing(centres, sc.nonuniform_spacing_cv)
    provenance = None
    if admin is not None:
        provenance = DefinitionProvenance(method="administrator", reviewed_by=admin.confirmed_by,
                                          reviewed_at=admin.confirmed_at)
    elif geom is not None:
        provenance = DefinitionProvenance(method=geom.method, reviewed_by=geom.verified_by,
                                          reviewed_at=geom.verified_at)
    return RowSlotModel(row=row, row_visibility=state, slot_source=source, slots=slots, spacing=spacing,
                        uncertain_ferrule_obs_ids=sorted(a.obs_id for a in unresolved),
                        definition_provenance=provenance)
