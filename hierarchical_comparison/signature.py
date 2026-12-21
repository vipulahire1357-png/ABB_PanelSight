"""Module A - immutable approved Golden Reference wiring signature: panelsight.wiring_signature.v1.

The signature records the administrator-approved *observed* wiring arrangement of one
Golden Reference version: per logical device the approved device ID, label state and,
per row, the left-to-right sequence of ferrule observations in the device-relative frame
with their geometry and bounded tolerances. Ordering uses the normalized u coordinate,
never OCR text or provider array order. Repeated IDs remain separate observations.

Approval of observed positions does not create terminal geometry. Verified terminal
intervals are copied only from administrator-confirmed or geometry-verified Phase 2 rows
and are labelled with their basis; otherwise ``verified_terminal`` is null.

The signature is bound to the reference ID and version, canonical image, original and
reviewed perception, correction history, reference spatial evidence, terminal slot model
and spatial configuration. It is sealed with a content digest and never edited in place:
a corrected reference is a new reference version with a new signature.
"""
from __future__ import annotations

from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from inspection_engine.v2_labels import label_assessment
from inspection_engine.v2_review import validate_reviewed
from spatial_engine.config import load_spatial_config
from spatial_engine.engine import coerce_perception, require_spatial_integrity, source_ref
from spatial_engine.geometry import DeviceFrame, center, r6
from spatial_engine.schemas import ACCEPTED_STATUSES, AssociationStatus, Reason, SpatialEvidence, sha256_json
from spatial_engine.slot_localization import check_reference
from spatial_engine.slot_schemas import TerminalSlotModel

from .tolerance import ToleranceCalibration, group_tolerances
from .wiring_config import WiringConfig, load_wiring_config

SIGNATURE_SCHEMA = "panelsight.wiring_signature.v1"
SIGNATURE_ALGORITHM = "panelsight.wiring_signature.algorithm.1.0.0"
DEFAULT_BANDS = {"upper": (-0.35, -0.02), "lower": (1.02, 1.35)}


class SignatureError(ValueError):
    """The wiring configuration cannot be approved; messages are administrator-facing."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class SignatureReference(_M):
    reference_id: str
    reference_version: str
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    image_width: int = Field(ge=1)
    image_height: int = Field(ge=1)
    perception_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Reviewed perception")
    original_perception_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    corrections_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    corrections: int = Field(ge=0)
    spatial_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    spatial_bound_to: Literal["original", "reviewed"]
    slot_model_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    spatial_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class OwnershipDecision(_M):
    obs_id: str
    device_obs_id: str
    row: Literal["upper", "lower"]


class RowConfirmation(_M):
    device_obs_id: str
    row: Literal["upper", "lower"]
    completeness: Literal["complete", "empty", "unresolved"]


class Approval(_M):
    method: Literal["administrator_wiring_approval"] = "administrator_wiring_approval"
    approved_by: str = Field(min_length=1, max_length=200)
    approved_at: str = Field(min_length=1, max_length=64)
    completeness_confirmed: bool = True
    rows: tuple[RowConfirmation, ...]
    ownership_decisions: tuple[OwnershipDecision, ...] = ()


class FerruleSignature(_M):
    ferrule_id: str
    obs_id: str
    text: str
    u: float
    v: float
    rel_box: tuple[float, float, float, float]
    association_basis: Literal["phase2_accepted", "administrator_decision", "provider_grouped"]


class VerifiedTerminal(_M):
    slot_id: str
    basis: Literal["admin_confirmed", "geometry_verified"]
    start: float
    end: float
    capacity: int | None = None
    expected_ferrule_count: int | None = None


class PositionSignature(_M):
    position_id: str
    index: int = Field(ge=1)
    u_center: float
    u_min: float
    u_max: float
    v_center: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    edge_distance: float = Field(description="Upper: distance above the top edge; lower: below the bottom edge (H units)")
    gap_prev: float | None = None
    gap_next: float | None = None
    tol_u: float = Field(gt=0)
    tol_v: float = Field(gt=0)
    tol_gap_prev: float | None = None
    tol_gap_next: float | None = None
    separation_bound_u: float | None = None
    tolerance_source: Literal["default", "calibrated"]
    ferrules: tuple[FerruleSignature, ...] = Field(min_length=1)
    verified_terminal: VerifiedTerminal | None = None

    @property
    def texts(self) -> list[str]:
        return [f.text for f in self.ferrules]


class RowSignature(_M):
    row: Literal["upper", "lower"]
    completeness: Literal["complete", "empty", "unresolved"]
    reference_row_visibility: str
    expected_count: int = Field(ge=0)
    band_v: tuple[float, float]
    positions: tuple[PositionSignature, ...] = ()
    terminal_basis: Literal["admin_confirmed", "geometry_verified", "none"] = "none"

    @model_validator(mode="after")
    def _check(self):
        count = sum(len(p.ferrules) for p in self.positions)
        if count != self.expected_count:
            raise ValueError("Row expected count disagrees with its positions")
        if self.completeness != "unresolved" and (self.completeness == "empty") != (count == 0):
            raise ValueError("Row completeness disagrees with its ferrules")
        if any(a.u_center > b.u_center for a, b in zip(self.positions, self.positions[1:])):
            raise ValueError("Row positions must be ordered left to right")
        if [p.index for p in self.positions] != list(range(1, len(self.positions) + 1)):
            raise ValueError("Row position indexes must be consecutive")
        if not self.band_v[0] < self.band_v[1]:
            raise ValueError("Invalid row band")
        return self

    def sequence(self) -> list[str]:
        return [t for p in self.positions for t in sorted(p.texts)]


class LabelSignature(_M):
    state: Literal["present", "absent_confirmed", "unresolved"]
    text: str | None
    obs_id: str
    box_px: tuple[int, int, int, int] | None = None
    rel_box: tuple[float, float, float, float] | None = None


class DeviceSignature(_M):
    device_key: str
    device_obs_id: str
    device_type: str
    box_px: tuple[int, int, int, int]
    frame_angle_deg: float = 0.0
    label: LabelSignature
    upper: RowSignature
    lower: RowSignature

    def row(self, name: str) -> RowSignature:
        return self.upper if name == "upper" else self.lower

    def positions(self):
        return [*self.upper.positions, *self.lower.positions]


class WiringSignature(_M):
    schema_version: Literal["panelsight.wiring_signature.v1"] = SIGNATURE_SCHEMA
    algorithm_version: str = SIGNATURE_ALGORITHM
    reference: SignatureReference
    approval: Approval
    tolerance_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    calibration_sha256: str | None = None
    devices: tuple[DeviceSignature, ...] = Field(max_length=128)
    unassigned_reference_observations: tuple[str, ...] = ()
    signature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _identity(self):
        keys = [d.device_key for d in self.devices]
        ids = [p.position_id for d in self.devices for p in d.positions()]
        obs = [f.obs_id for d in self.devices for p in d.positions() for f in p.ferrules]
        if len(keys) != len(set(keys)) or len(ids) != len(set(ids)) or len(obs) != len(set(obs)):
            raise ValueError("Signature identities must be unique")
        if self.approval.completeness_confirmed and (self.unassigned_reference_observations or any(
                d.label.state == "unresolved" or d.upper.completeness == "unresolved" or
                d.lower.completeness == "unresolved" for d in self.devices)):
            raise ValueError("Unresolved evidence cannot be marked complete")
        return self

    def content_sha256(self) -> str:
        return sha256_json(self.model_dump(mode="json", exclude={"signature_sha256"}))

    def verify_integrity(self) -> bool:
        return self.content_sha256() == self.signature_sha256

    def device(self, obs_id: str) -> DeviceSignature | None:
        return next((d for d in self.devices if d.device_obs_id == obs_id), None)

    def position_ids(self) -> set[str]:
        return {p.position_id for d in self.devices for p in d.positions()}


def load_signature(value: Any) -> WiringSignature:
    try:
        data = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
        sig = WiringSignature.model_validate(data)
    except (ValidationError, TypeError, ValueError) as exc:
        raise ValueError("Wiring signature is malformed") from exc
    if not sig.verify_integrity():
        raise ValueError("Wiring signature digest does not match its content")
    return sig


def _stack_groups(items: list[dict], merge: float) -> list[list[dict]]:
    """Group ferrules sharing an indistinguishable horizontal position."""
    groups: list[list[dict]] = []
    for item in sorted(items, key=lambda i: (i["u"], i["v"], i["obs_id"])):
        if groups:
            last = groups[-1]
            ref = sum(i["u"] for i in last) / len(last)
            width = (sum(i["w"] for i in last) / len(last) + item["w"]) / 2
            if abs(item["u"] - ref) < merge * width:
                last.append(item)
                continue
        groups.append([item])
    return groups


def reference_owner(a, observation, modelled, *, allow_provider_grouping=False):
    """Retain explicit provider grouping when geometry supports the same row without a conflict."""
    if a.status in ACCEPTED_STATUSES:
        return a.selected_parent_device_id, a.selected_row, "phase2_accepted"
    permitted = {Reason.AMBIGUOUS_DEVICE_BOUNDARY, Reason.UNCERTAIN_DEVICE_VISIBILITY}
    parent, row = a.provider_parent_device_id, a.provider_row
    if (allow_provider_grouping and a.status == AssociationStatus.INSUFFICIENT_EVIDENCE and
            a.phase1_association == "provider_observed" and observation.parent_device_id == parent and
            observation.row == row and parent in modelled and row in ("upper", "lower") and
            (a.best_device_obs_id, a.best_row) == (parent, row) and set(a.reasons) <= permitted and
            any(c.passed_gates and (c.device_obs_id, c.row) == (parent, row) for c in a.candidates)):
        return parent, row, "provider_grouped"
    return None


def build_wiring_signature(*, reviewed_perception: Mapping, original_perception: Mapping, corrections: list,
                           spatial: Any, slot_model: Any, reference_id: str, reference_version: str | int,
                           approval: Mapping | Approval, spatial_config: Any = None,
                           wiring_config: Any = None, calibration: ToleranceCalibration | None = None,
                           allow_unresolved: bool = False) -> WiringSignature:
    """Seal the approved wiring configuration. Raises SignatureError with actionable messages."""
    cfg: WiringConfig = load_wiring_config(wiring_config)
    tol_cfg = cfg.tolerance
    errors: list[str] = []
    try:
        validate_reviewed(dict(original_perception), dict(reviewed_perception), corrections)
        reviewed = coerce_perception(dict(reviewed_perception))
        original = coerce_perception(dict(original_perception))
        sp = require_spatial_integrity(spatial if isinstance(spatial, SpatialEvidence) else SpatialEvidence.model_validate(spatial))
        model = slot_model if isinstance(slot_model, TerminalSlotModel) else TerminalSlotModel.model_validate(slot_model)
        check_reference(model, (str(reference_id), str(reference_version)))
        scfg = load_spatial_config(spatial_config)
        appr = approval if isinstance(approval, Approval) else Approval.model_validate(dict(approval))
    except SignatureError:
        raise
    except Exception as exc:  # contract errors become one actionable message
        raise SignatureError([f"Reference evidence cannot be approved: {exc}"]) from exc
    if sp.source == source_ref(original):
        bound = "original"
    elif sp.source == source_ref(reviewed):
        bound = "reviewed"
    else:
        raise SignatureError(["Spatial evidence is not bound to this reference perception."])
    if (model.reference.spatial_sha256 != sp.content_sha256() or model.config_sha256 != sp.config_sha256
            or sp.config_sha256 != scfg.sha256() or reviewed.image is None):
        raise SignatureError(["Terminal slot model, spatial evidence and configuration are not bound together."])
    if calibration is not None and calibration.calibration_sha256 != calibration.content_sha256():
        raise SignatureError(["Tolerance calibration record is modified."])
    obs = {o.obs_id: o for o in reviewed.observations()}
    devices = {d.obs_id: d for d in [*reviewed.devices, *reviewed.partial_devices]}
    partial = {d.obs_id for d in reviewed.partial_devices}
    assoc = {a.obs_id: a for a in sp.associations}
    confirmations = {(r.device_obs_id, r.row): r.completeness for r in appr.rows}
    if len(confirmations) != len(appr.rows):
        errors.append("Each device row can be confirmed once.")
    decisions = {d.obs_id: d for d in appr.ownership_decisions}
    if len(decisions) != len(appr.ownership_decisions):
        errors.append("Each ferrule ownership decision can be recorded once.")
    owner: dict[tuple[str, str], list[tuple[Any, str]]] = {}
    unresolved_global = []
    unresolved_rows: set[tuple[str, str]] = set()
    known_devices = {m.reference_device_obs_id for m in model.devices}

    def mark_unresolved(a):
        related = ({a.best_device_obs_id, a.provider_parent_device_id, *a.candidate_parent_device_ids} - {None}) & known_devices
        rows = {r for r in (a.best_row, a.provider_row, *a.candidate_rows) if r in ("upper", "lower")}
        # A rowless observation can affect either row of its possible device.
        for device_id in related or known_devices:
            for row in rows or {"upper", "lower"}:
                unresolved_rows.add((device_id, row))
        unresolved_global.append(a.obs_id)

    for a in sp.associations:
        resolved = reference_owner(a, obs[a.obs_id], known_devices, allow_provider_grouping=allow_unresolved)
        if resolved and a.obs_id not in decisions:
            device_id, row, basis = resolved
            owner.setdefault((device_id, row), []).append((a, basis))
            continue
        d = decisions.get(a.obs_id)
        if d is not None:
            allowed = {(c.device_obs_id, c.row) for c in a.candidates if c.passed_gates}
            if a.status in ACCEPTED_STATUSES:
                allowed.add((a.selected_parent_device_id, a.selected_row))
            if (d.device_obs_id, d.row) not in allowed:
                errors.append(f"Ferrule {a.obs_id} cannot be assigned to {d.device_obs_id} {d.row}: not a geometric candidate.")
                continue
            owner.setdefault((d.device_obs_id, d.row), []).append((a, "administrator_decision"))
            continue
        if allow_unresolved:
            mark_unresolved(a)
            continue
        related = {a.best_device_obs_id, a.provider_parent_device_id, *a.candidate_parent_device_ids} - {None}
        if related & {m.reference_device_obs_id for m in model.devices}:
            errors.append(f"Assign ferrule {a.obs_id} ({obs[a.obs_id].text or 'unreadable'}) to a device row; "
                          f"its ownership is {a.status.value}.")
        else:
            unresolved_global.append(a.obs_id)
            errors.append(f"Ferrule {a.obs_id} has no confirmed device row; recapture the reference.")
    for oid in decisions:
        if oid not in assoc:
            errors.append(f"Ownership decision refers to unknown ferrule {oid}.")
    out_devices = []
    known = {d.reference_device_obs_id for d in model.devices}
    for key in confirmations:
        if key[0] not in known:
            errors.append(f"Row confirmation refers to an unmodelled device {key[0]}.")
    for md in model.devices:
        dev = devices[md.reference_device_obs_id]
        frame = DeviceFrame.from_box(md.box_px, md.frame_angle_deg)
        state = label_assessment(dev, partial=dev.obs_id in partial)
        if state in ("review", "missing") and not allow_unresolved:
            errors.append(f"Resolve the required device identification label of {md.reference_device_key}.")
            continue
        lbl = dev.device_id
        label = LabelSignature(state="present" if state is None else "unresolved" if allow_unresolved else "absent_confirmed",
                               text=lbl.text if state is None else None, obs_id=lbl.obs_id,
                               box_px=tuple(lbl.box_px) if lbl.box_px else None,
                               rel_box=tuple(r6(v) for v in frame.to_rel_box(lbl.box_px)) if lbl.box_px else None)
        rows = {}
        for row in ("upper", "lower"):
            members = owner.get((md.reference_device_obs_id, row), [])
            completeness = confirmations.get((md.reference_device_obs_id, row))
            if completeness is None:
                errors.append(f"Confirm the {row} row of {md.reference_device_key} as complete or empty.")
                continue
            if completeness == "unresolved" and not allow_unresolved:
                errors.append(f"Confirm the {row} row of {md.reference_device_key} as complete or empty.")
                continue
            visibility = getattr(dev.rows, row)
            if allow_unresolved and ((md.reference_device_obs_id, row) in unresolved_rows or
                    completeness == "unresolved" or visibility != ("empty" if completeness == "empty" else "present") or
                    (completeness == "empty" and members) or (completeness == "complete" and not members)):
                completeness = "unresolved"
            if completeness != "unresolved" and visibility != ("empty" if completeness == "empty" else "present"):
                errors.append(f"Resolve the {row} row visibility of {md.reference_device_key} before approval.")
                continue
            if completeness == "empty" and members:
                errors.append(f"The {row} row of {md.reference_device_key} contains ferrules and cannot be empty.")
                continue
            if completeness == "complete" and not members:
                errors.append(f"The {row} row of {md.reference_device_key} has no ferrules; confirm it as empty.")
                continue
            items = []
            for a, basis in members:
                o = obs[a.obs_id]
                if o.status != "ok" or not (o.text or "").strip() or o.box_px is None:
                    if allow_unresolved:
                        completeness = "unresolved"
                        unresolved_global.append(a.obs_id)
                        continue
                    errors.append(f"Resolve the OCR of ferrule {a.obs_id} on {md.reference_device_key} {row}.")
                    continue
                rel = frame.to_rel_box(o.box_px)
                u, v = frame.to_rel_point(*center(o.box_px))
                items.append({"obs_id": o.obs_id, "text": o.text.strip(), "u": u, "v": v, "rel": rel,
                              "w": rel[2] - rel[0], "h": rel[3] - rel[1], "basis": basis})
            groups = _stack_groups(items, tol_cfg.stack_merge_fraction)
            centres = [sum(i["u"] for i in g) / len(g) for g in groups]
            widths = [sum(i["w"] for i in g) / len(g) for g in groups]
            heights = [sum(i["h"] for i in g) / len(g) for g in groups]
            marker = "U" if row == "upper" else "L"
            calibrated = {}
            if calibration is not None:
                for gi in range(len(groups)):
                    pid = f"{md.reference_device_key}-W{marker}{gi + 1:02d}"
                    if pid in calibration.positions:
                        calibrated[gi] = calibration.positions[pid]
            tols = group_tolerances(centres, widths, heights, tol_cfg, calibrated)
            rm = getattr(md, row)
            basis = {"administrator": "admin_confirmed", "verified_geometry": "geometry_verified"}.get(rm.slot_source, "none")
            positions = []
            for gi, (g, t) in enumerate(zip(groups, tols)):
                pid = f"{md.reference_device_key}-W{marker}{gi + 1:02d}"
                vc = sum(i["v"] for i in g) / len(g)
                terminal = None
                if basis != "none":
                    slot = next((s for s in rm.slots if s.u_min <= centres[gi] <= s.u_max), None)
                    if slot is not None:
                        terminal = VerifiedTerminal(slot_id=slot.slot_id, basis=basis, start=slot.u_min, end=slot.u_max,
                                                    capacity=slot.capacity, expected_ferrule_count=slot.expected_ferrule_count)
                ferrules = tuple(FerruleSignature(ferrule_id=f"{pid}.{k + 1}", obs_id=i["obs_id"], text=i["text"],
                                                  u=r6(i["u"]), v=r6(i["v"]), rel_box=tuple(r6(x) for x in i["rel"]),
                                                  association_basis=i["basis"]) for k, i in enumerate(g))
                positions.append(PositionSignature(
                    position_id=pid, index=gi + 1, u_center=r6(centres[gi]), u_min=r6(min(i["rel"][0] for i in g)),
                    u_max=r6(max(i["rel"][2] for i in g)), v_center=r6(vc), width=r6(widths[gi]), height=r6(heights[gi]),
                    edge_distance=r6(-vc if row == "upper" else vc - 1.0),
                    gap_prev=r6(centres[gi] - centres[gi - 1]) if gi > 0 else None,
                    gap_next=r6(centres[gi + 1] - centres[gi]) if gi + 1 < len(groups) else None,
                    tol_u=t.tol_u, tol_v=t.tol_v, tol_gap_prev=t.tol_gap_prev, tol_gap_next=t.tol_gap_next,
                    separation_bound_u=t.separation_bound_u, tolerance_source=t.source, ferrules=ferrules,
                    verified_terminal=terminal))
            if items:
                band = (r6(min(i["rel"][1] for i in items) - tol_cfg.band_padding_v),
                        r6(max(i["rel"][3] for i in items) + tol_cfg.band_padding_v))
            else:
                band = DEFAULT_BANDS[row]
            rows[row] = RowSignature(row=row, completeness=completeness,
                                     reference_row_visibility=getattr(dev.rows, row),
                                     expected_count=sum(len(p.ferrules) for p in positions), band_v=band,
                                     positions=tuple(positions), terminal_basis=basis)
        if len(rows) == 2:
            out_devices.append(DeviceSignature(device_key=md.reference_device_key, device_obs_id=md.reference_device_obs_id,
                                               device_type=md.device_type, box_px=tuple(md.box_px),
                                               frame_angle_deg=md.frame_angle_deg, label=label,
                                               upper=rows["upper"], lower=rows["lower"]))
    if model.excluded_devices and not allow_unresolved:
        errors.extend(f"Device {e.reference_device_obs_id} is excluded from the terminal model ({', '.join(e.reasons)}); "
                      "recapture the reference so that every device is fully visible." for e in model.excluded_devices)
    if not model.devices and not allow_unresolved:
        errors.append("No eligible device was found in the reference.")
    if errors:
        raise SignatureError(sorted(dict.fromkeys(errors)))
    if allow_unresolved and (unresolved_global or model.excluded_devices or not model.devices or
            any(d.label.state == "unresolved" or d.upper.completeness == "unresolved" or
                d.lower.completeness == "unresolved" for d in out_devices)):
        appr = appr.model_copy(update={"completeness_confirmed": False})
    img = reviewed.image
    reference = SignatureReference(
        reference_id=str(reference_id), reference_version=str(reference_version), image_sha256=img.sha256,
        image_width=img.original_width, image_height=img.original_height,
        perception_sha256=sha256_json(reviewed.model_dump(mode="json")),
        original_perception_sha256=sha256_json(original.model_dump(mode="json")),
        corrections_sha256=sha256_json(list(corrections)), corrections=len(corrections),
        spatial_sha256=sp.content_sha256(), spatial_bound_to=bound, slot_model_sha256=model.model_sha256,
        spatial_config_sha256=scfg.sha256())
    draft = WiringSignature(reference=reference, approval=appr, tolerance_config_sha256=cfg.sha256(),
                            calibration_sha256=calibration.calibration_sha256 if calibration else None,
                            devices=tuple(out_devices), unassigned_reference_observations=tuple(sorted(unresolved_global)),
                            signature_sha256="0" * 64)
    return draft.model_copy(update={"signature_sha256": draft.content_sha256()})
