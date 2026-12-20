"""Version-aware handling of reviewed perception without flattening device groups."""
from __future__ import annotations

from copy import deepcopy

from inspection_engine import load_settings
from inspection_engine.redaction import redact
from inspection_engine.schemas import PerceptionResult, ProcessingStatus
from inspection_engine.v2_schemas import PerceptionV2, SCHEMA_VERSION_V2

BLOCKING_CODES = {"INVALID_BOX", "MISSING_BOX", "MALFORMED_OBSERVATION", "MISSING_FIELD", "INVALID_FIELD",
                  "RESPONSE_TRUNCATED", "LIMIT_EXCEEDED"}


def is_hierarchical(data):
    return isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION_V2


def parse_perception(data):
    return (PerceptionV2 if is_hierarchical(data) else PerceptionResult).model_validate(data)


def _observations(data):
    for device in [*data["devices"], *data["partial_devices"]]:
        yield device["device_id"]
        yield from device["upper"]
        yield from device["lower"]
        yield from device["unassigned"]
    yield from data["unassigned"]


def edit_hierarchy(data, edits, *, corrections, actor, revision, text_only=False, timestamp):
    """Apply OCR-only edits to a copy, with globally unique observation IDs."""
    result = PerceptionV2.model_validate(data).model_dump(mode="json")
    if not isinstance(edits, dict):
        raise ValueError("Edits must be keyed by observation ID.")
    observations = {o["obs_id"]: o for o in _observations(result)}
    audit = list(corrections)
    secrets = load_settings().secrets()
    for obs_id, fields in edits.items():
        obs = observations.get(obs_id)
        if not obs or not obs["box_valid"] or not obs["box_px"]:
            raise ValueError("Only localized observations can be corrected.")
        if text_only:
            if not isinstance(fields, str):
                raise ValueError("Corrected labels must be text.")
            if fields == (obs["text"] or ""):
                continue
            fields = {"text": fields or None, "status": "ok" if fields.strip() else "unreadable"}
        if not isinstance(fields, dict) or not fields or set(fields) - {"text", "status"}:
            raise ValueError("Only OCR text and status can be corrected.")
        clean = dict(fields)
        if "text" in clean:
            value = clean["text"]
            if value is not None and (not isinstance(value, str) or len(value) > 200 or
                                      any(ord(c) < 32 or ord(c) == 127 for c in value)):
                raise ValueError("Corrected labels must be valid text of at most 200 characters.")
            clean["text"] = redact(value, secrets) if value else None
        if "status" in clean and clean["status"] not in ("ok", "unreadable", "ambiguous", "occluded", "unavailable"):
            raise ValueError("Invalid OCR status.")
        new_text, new_status = clean.get("text", obs["text"]), clean.get("status", obs["status"])
        if (new_status == "ok" and not (new_text and new_text.strip()) or
                new_status in ("unreadable", "unavailable") and new_text is not None):
            raise ValueError("OCR text and status must agree.")
        for field, value in clean.items():
            if obs[field] != value:
                audit.append({"obs_id": obs_id, "field": field, "before": obs[field], "after": value,
                              "actor": actor, "timestamp": timestamp, "revision": revision + 1,
                              "source": "manual_correction"})
                obs[field] = value
    return PerceptionV2.model_validate(result).model_dump(mode="json"), audit


def validate_reviewed(original, reviewed, corrections):
    """Replay the OCR audit against immutable primary evidence."""
    original = PerceptionV2.model_validate(original).model_dump(mode="json")
    reviewed = PerceptionV2.model_validate(reviewed).model_dump(mode="json")
    replay = deepcopy(original)
    observations = {o["obs_id"]: o for o in _observations(replay)}
    if not isinstance(corrections, list):
        raise ValueError("Invalid correction audit.")
    for edit in corrections:
        if not isinstance(edit, dict) or edit.get("field") not in ("text", "status"):
            raise ValueError("Invalid correction audit.")
        obs = observations.get(edit.get("obs_id"))
        field = edit["field"]
        if not obs or not obs["box_valid"] or obs[field] != edit.get("before"):
            raise ValueError("Correction audit does not match the original evidence.")
        obs[field] = edit.get("after")
    if replay != reviewed:
        raise ValueError("Reviewed evidence differs from the original and correction audit.")


def structural_errors(result):
    errors = []
    if result.status == ProcessingStatus.ERROR:
        errors.append("An ERROR result cannot be submitted.")
    if not result.devices:
        errors.append("At least one valid device must be localized.")
    if any(i.code.value in BLOCKING_CODES for i in result.issues):
        errors.append("The perception result contains blocking validation errors.")
    for device in [*result.devices, *result.partial_devices]:
        if not device.device.box_valid or not device.device.box_px:
            errors.append(f"{device.obs_id} has no validated device bounding box.")
    return errors


def reference_errors(result, payload):
    errors = structural_errors(result)
    devices = [*result.devices, *result.partial_devices]
    for device in devices:
        label = device.device_id
        if ((label.text and (not label.text.strip() or not label.box_valid or not label.box_px or label.status != "ok")) or
                (label.status == "ok" and not label.text)):
            errors.append(f"Resolve device label {label.obs_id} before submission.")
        for obs in [*device.upper, *device.lower, *device.unassigned]:
            if not obs.box_valid or not obs.box_px or not obs.text or not obs.text.strip() or obs.status != "ok":
                errors.append(f"Resolve OCR and bounding box for {obs.obs_id} before submission.")
    for obs in result.unassigned:
        if not obs.box_valid or not obs.box_px or not obs.text or not obs.text.strip() or obs.status != "ok":
            errors.append(f"Resolve OCR and bounding box for {obs.obs_id} before submission.")
    reviewed = payload.get("reviewed_devices")
    if (not isinstance(reviewed, list) or any(not isinstance(x, str) for x in reviewed) or
            set(reviewed) != {d.obs_id for d in devices}):
        errors.append("Confirm review of every device and its rows.")
    if result.unassigned and payload.get("reviewed_unassigned") is not True:
        errors.append("Confirm review of unassigned observations.")
    if payload.get("confirmed") is not True:
        errors.append("Confirm that you reviewed the generated Golden Reference.")
    return errors
