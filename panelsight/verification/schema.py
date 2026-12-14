"""Strict observation schemas and fail-closed parsing of model output (untrusted input)."""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, model_validator

MAX_RESPONSE_CHARS = 200_000
MAX_LABEL_LEN = 64
_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL | re.IGNORECASE)


class InvalidModelResponse(ValueError):
    """The model output violated the contract. Never silently repaired."""


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mark: StrictInt = Field(ge=1)
    status: Literal["READABLE", "UNREADABLE", "NOT_VISIBLE", "NOT_A_FERRULE"]
    detected_label: Optional[StrictStr] = Field(max_length=MAX_LABEL_LEN)
    terminal_label: Optional[StrictStr] = Field(default=None, max_length=MAX_LABEL_LEN)
    orientation: Literal["UPRIGHT", "ROTATED_90", "ROTATED_180", "ROTATED_270", "UNKNOWN"] = "UNKNOWN"
    issue: Optional[Literal["GLARE", "BLUR", "OCCLUDED", "OUT_OF_FRAME", "PARTIAL", "LOW_RESOLUTION", "OTHER"]]

    @model_validator(mode="after")
    def _consistency(self) -> "Observation":
        if self.status == "READABLE":
            if not self.detected_label or not self.detected_label.strip():
                raise ValueError(f"mark {self.mark}: READABLE requires a non-empty detected_label")
            if self.issue is not None:
                raise ValueError(f"mark {self.mark}: READABLE must have issue=null")
        else:
            if self.detected_label is not None:
                raise ValueError(f"mark {self.mark}: {self.status} must have detected_label=null (no guessing)")
            if self.status == "UNREADABLE" and self.issue is None:
                raise ValueError(f"mark {self.mark}: UNREADABLE requires an issue")
        for v in (self.detected_label, self.terminal_label):
            if v is not None and any(ord(c) < 32 for c in v):
                raise ValueError(f"mark {self.mark}: control characters in label")
        return self


class ObservationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    observations: list[Observation]


class Detection(BaseModel):
    """Legacy panelsight.image.v1 extraction item (short keys, as in the original prototype)."""
    model_config = ConfigDict(extra="forbid")
    k: Literal["device", "device_id_label", "ferrule"]
    i: str = Field(max_length=MAX_LABEL_LEN)
    b: list[int] = Field(min_length=4, max_length=4)


class DetectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    detections: list[Detection]


def _load_json(text: Optional[str]) -> Any:
    if text is None or not str(text).strip():
        raise InvalidModelResponse("empty response")
    if len(text) > MAX_RESPONSE_CHARS:
        raise InvalidModelResponse("response exceeds size limit")
    cleaned = text.strip()
    m = _FENCE.match(cleaned)
    if m:  # a single markdown fence wrapping the whole payload is a transport artefact, not content
        cleaned = m.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise InvalidModelResponse(f"malformed or truncated JSON: {exc.msg} at pos {exc.pos}") from None


def parse_observations(text: Optional[str], expected_marks: list[int]) -> ObservationResponse:
    data = _load_json(text)
    if not isinstance(data, dict):
        raise InvalidModelResponse("top-level JSON must be an object")
    try:
        resp = ObservationResponse.model_validate(data)
    except ValidationError as exc:
        raise InvalidModelResponse("schema violation: " + "; ".join(
            f"{'/'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:8])) from None
    seen: set[int] = set()
    expected = set(expected_marks)
    for o in resp.observations:
        if o.mark not in expected:
            raise InvalidModelResponse(f"invalid mark id {o.mark} (expected {sorted(expected)})")
        if o.mark in seen:
            raise InvalidModelResponse(f"duplicate observation for mark {o.mark}")
        seen.add(o.mark)
    missing = expected - seen
    if missing:
        raise InvalidModelResponse(f"missing observations for marks {sorted(missing)}")
    resp.observations.sort(key=lambda o: o.mark)
    return resp


def parse_detections(text: Optional[str]) -> DetectionResponse:
    data = _load_json(text)
    try:
        return DetectionResponse.model_validate(data)
    except ValidationError as exc:
        raise InvalidModelResponse("detection schema violation: " + "; ".join(
            f"{'/'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:8])) from None


def observation_json_schema(marks: list[int]) -> dict:
    """Provider-facing JSON Schema (server-side enforcement where supported).
    Local validation is ALWAYS applied in addition."""
    nullable_str = {"type": ["string", "null"], "maxLength": MAX_LABEL_LEN}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["observations"],
        "properties": {
            "observations": {
                "type": "array",
                "minItems": len(marks),
                "maxItems": len(marks),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["mark", "status", "detected_label", "terminal_label", "orientation", "issue"],
                    "properties": {
                        "mark": {"type": "integer", "enum": list(marks)},
                        "status": {"type": "string", "enum": ["READABLE", "UNREADABLE", "NOT_VISIBLE", "NOT_A_FERRULE"]},
                        "detected_label": nullable_str,
                        "terminal_label": nullable_str,
                        "orientation": {"type": "string",
                                        "enum": ["UPRIGHT", "ROTATED_90", "ROTATED_180", "ROTATED_270", "UNKNOWN"]},
                        "issue": {"type": ["string", "null"],
                                  "enum": ["GLARE", "BLUR", "OCCLUDED", "OUT_OF_FRAME", "PARTIAL", "LOW_RESOLUTION",
                                           "OTHER", None]},
                    },
                },
            }
        },
    }
