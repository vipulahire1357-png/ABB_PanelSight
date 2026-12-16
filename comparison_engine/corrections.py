"""Correction-audit compatibility adapter.

Phase 2 (Golden Reference) and Phase 3 (inspection) record manual corrections in different
formats:

  Phase 2: {"obs_id", "field", "before", "after", "admin_name", "timestamp", "revision"}
           fields: name | text | status | disposition (ROW_UPPER/ROW_LOWER) | reviewed (UNASSIGNED)
  Phase 3: {"obs_id", "field", "original_ai_value", "previous_reviewed_value",
            "new_reviewed_value", "associate_name", "timestamp", "revision", "source"}
           fields: name (DEVICE) | text

Both are normalized into AuditEntry. The reviewed perception is then audited against the
original AI perception: every changed reviewed value must be explained by an unbroken audit
chain, and structural evidence (identity, row, kind, coordinates) must be unchanged.
Manually entered names are attribution only, not authenticated identity.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from inspection_engine.schemas import PerceptionResult

from .exceptions import EvidenceError

REFERENCE_FIELDS = {"name", "text", "status", "disposition", "reviewed"}
INSPECTION_FIELDS = {"name", "text"}
STRUCTURAL_FIELDS = ("obs_id", "kind", "row", "box_px", "box_ai", "raw_box", "box_valid")


@dataclass(frozen=True)
class AuditEntry:
    index: int
    obs_id: str
    field: str
    before: Any
    after: Any
    original_ai_value: Any
    actor: str | None
    actor_role: str
    timestamp: str | None
    revision: Any
    source: str
    format: str

    def to_dict(self) -> dict:
        return {"index": self.index, "obs_id": self.obs_id, "field": self.field, "before": self.before,
                "after": self.after, "original_ai_value": self.original_ai_value, "actor": self.actor,
                "actor_role": self.actor_role, "actor_authenticated": False, "timestamp": self.timestamp,
                "revision": self.revision, "source": self.source, "format": self.format}


@dataclass
class ObservationAudit:
    text_corrected: bool = False      # final text/name explained by a valid audit chain that changed it
    status_corrected: bool = False    # final status explained by a valid audit chain (Phase 2 only)
    problems: list[str] = field(default_factory=list)


@dataclass
class AuditReport:
    role: str
    entries: list[AuditEntry]
    observations: dict[str, ObservationAudit]
    problems: list[str]
    row_dispositions: dict[str, Any]
    unassigned_confirmed: bool

    def obs(self, obs_id: str) -> ObservationAudit:
        return self.observations.get(obs_id, ObservationAudit())

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "entries": [e.to_dict() for e in self.entries],
            "corrected_observations": sorted(k for k, v in self.observations.items() if v.text_corrected or v.status_corrected),
            "problems": list(self.problems),
            "observation_problems": {k: v.problems for k, v in sorted(self.observations.items()) if v.problems},
            "row_dispositions": self.row_dispositions,
            "unassigned_confirmed": self.unassigned_confirmed,
            "attribution_note": "Names in correction records are self-reported attribution, not authenticated identity.",
        }


def normalize_corrections(raw: Any, role: str) -> tuple[list[AuditEntry], list[str]]:
    problems: list[str] = []
    entries: list[AuditEntry] = []
    if raw is None:
        return entries, problems
    if not isinstance(raw, list):
        return entries, ["corrections_not_a_list"]
    for index, item in enumerate(raw):
        if not isinstance(item, dict) or not isinstance(item.get("obs_id"), str) or not isinstance(item.get("field"), str):
            problems.append(f"correction[{index}]_malformed")
            continue
        if "new_reviewed_value" in item:
            entries.append(AuditEntry(index, item["obs_id"], item["field"], item.get("previous_reviewed_value"),
                                      item.get("new_reviewed_value"), item.get("original_ai_value"),
                                      item.get("associate_name"), "associate", item.get("timestamp"),
                                      item.get("revision"), str(item.get("source", "manual_correction")), "phase3"))
        elif "before" in item and "after" in item:
            entries.append(AuditEntry(index, item["obs_id"], item["field"], item.get("before"), item.get("after"),
                                      None, item.get("admin_name"), "administrator", item.get("timestamp"),
                                      item.get("revision"), "manual_correction", "phase2"))
        else:
            problems.append(f"correction[{index}]_unknown_format")
    return entries, problems


def _value_map(p: PerceptionResult) -> dict[tuple[str, str], Any]:
    values: dict[tuple[str, str], Any] = {}
    if p.device is not None:
        values[("DEVICE", "name")] = p.device.name
        values[("DEVICE", "status")] = p.device.status
    for obs in p.observations():
        values[(obs.obs_id, "text")] = obs.text
        values[(obs.obs_id, "status")] = obs.status
    values[("ROW_UPPER", "disposition")] = p.rows.upper
    values[("ROW_LOWER", "disposition")] = p.rows.lower
    return values


def _structure(p: PerceptionResult) -> dict[str, Any]:
    def obs_struct(o):
        return {k: getattr(o, k, None) for k in STRUCTURAL_FIELDS}
    return {
        "device": None if p.device is None else {k: getattr(p.device, k) for k in ("obs_id", "box_px", "box_ai", "raw_box", "box_valid")},
        "device_id": None if p.device_id is None else obs_struct(p.device_id),
        "upper": [obs_struct(o) for o in p.upper],
        "lower": [obs_struct(o) for o in p.lower],
        "unassigned": [obs_struct(o) for o in p.unassigned],
        "devices_reported": p.devices_reported,
    }


def _immutable_evidence(p: PerceptionResult, role: str) -> dict:
    """Remove only fields that the corresponding editor can legitimately change."""
    data = p.model_dump(mode="json")
    if data["device"] is not None:
        data["device"].pop("name", None)
    observations = ([data["device_id"]] if data["device_id"] else [])
    observations += data["upper"] + data["lower"] + data["unassigned"]
    for observation in observations:
        observation.pop("text", None)
        if role == "reference":
            observation.pop("status", None)
    if role == "reference":
        data.pop("rows", None)
    return data


def audit(original: PerceptionResult, reviewed: PerceptionResult, raw_corrections: Any, role: str,
          *, structural_error_code: str) -> AuditReport:
    """Validate that reviewed perception = original perception + audited permitted edits."""
    if (_structure(original) != _structure(reviewed) or
            _immutable_evidence(original, role) != _immutable_evidence(reviewed, role)):
        raise EvidenceError("STRUCTURAL_EVIDENCE_MODIFIED",
                            f"{role} reviewed perception changes evidence outside permitted label corrections.",
                            context=structural_error_code)
    entries, problems = normalize_corrections(raw_corrections, role)
    permitted = REFERENCE_FIELDS if role == "reference" else INSPECTION_FIELDS
    original_values, reviewed_values = _value_map(original), _value_map(reviewed)
    observations: dict[str, ObservationAudit] = {}
    chains: dict[tuple[str, str], list[AuditEntry]] = {}
    known_ids = {k[0] for k in reviewed_values} | {"UNASSIGNED"}
    for entry in entries:
        if entry.field not in permitted:
            problems.append(f"{entry.obs_id}:{entry.field}:field_not_permitted")
            observations.setdefault(entry.obs_id, ObservationAudit()).problems.append("field_not_permitted")
            continue
        if entry.obs_id not in known_ids:
            problems.append(f"{entry.obs_id}:unknown_observation")
            continue
        if entry.field == "reviewed":
            continue
        chains.setdefault((entry.obs_id, entry.field), []).append(entry)

    for key in sorted(set(original_values) | set(reviewed_values)):
        obs_id, fld = key
        before, after = original_values.get(key), reviewed_values.get(key)
        chain = chains.get(key, [])
        state = observations.setdefault(obs_id, ObservationAudit())
        if not chain:
            if before != after:
                state.problems.append(f"unaudited_{fld}_change")
                problems.append(f"{obs_id}:{fld}:unaudited_change")
            continue
        valid = chain[0].before == before and chain[-1].after == after
        valid = valid and all(chain[i].after == chain[i + 1].before for i in range(len(chain) - 1))
        if fld == "status" and before == "occluded" and after != "occluded":
            valid = False
        if role == "inspection" and chain[0].original_ai_value != before:
            valid = False
        if not valid:
            state.problems.append(f"invalid_{fld}_audit_chain")
            problems.append(f"{obs_id}:{fld}:audit_chain_does_not_match_values")
            continue
        if before != after:
            if fld in ("text", "name"):
                state.text_corrected = True
            elif fld == "status":
                state.status_corrected = True
    unassigned_confirmed = any(e.obs_id == "UNASSIGNED" and e.field == "reviewed" and e.after is True for e in entries)
    dispositions = {"upper": reviewed.rows.upper, "lower": reviewed.rows.lower}
    return AuditReport(role, entries, {k: v for k, v in observations.items()}, problems, dispositions, unassigned_confirmed)
