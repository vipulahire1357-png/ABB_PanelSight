"""Replay OCR corrections while keeping hierarchical geometry and associations immutable."""
from copy import deepcopy

from .v2_schemas import PerceptionV2


def observations_in_data(data):
    for device in [*data["devices"], *data["partial_devices"]]:
        yield device["device_id"]
        yield from device["upper"]
        yield from device["lower"]
        yield from device["unassigned"]
    yield from data["unassigned"]


def validate_reviewed(original, reviewed, corrections):
    original = PerceptionV2.model_validate(original).model_dump(mode="json")
    reviewed = PerceptionV2.model_validate(reviewed).model_dump(mode="json")
    replay = deepcopy(original)
    observations = {o["obs_id"]: o for o in observations_in_data(replay)}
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
