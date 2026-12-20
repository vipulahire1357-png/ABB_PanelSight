"""Schema routing helper for application integration.

is_hierarchical_evidence mirrors the condition used by the baseline
comparison_engine.input_validation.load_evidence to reject hierarchical evidence with
UNSUPPORTED_SCHEMA. Callers route such evidence to Phase 4 before invoking the legacy
single-device engine; the legacy guard stays in place as defence in depth.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

V2_REFERENCE = "panelsight.golden_reference.v2"
V2_INSPECTION = "panelsight.inspection.v2"
V2_PERCEPTION = "panelsight.perception.v2"


def _as_dict(value: Any) -> dict | None:
    if isinstance(value, dict):
        return value
    try:
        if isinstance(value, (str, Path)):
            value = Path(value).read_bytes()
        if isinstance(value, (bytes, bytearray, memoryview)):
            data = json.loads(bytes(value).decode("utf-8"))
            return data if isinstance(data, dict) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return None


def is_hierarchical_evidence(golden_reference: Any, inspection: Any) -> bool:
    ref, insp = _as_dict(golden_reference), _as_dict(inspection)
    if ref is None or insp is None:
        return False
    return (ref.get("metadata_schema_version") == V2_REFERENCE or insp.get("metadata_schema_version") == V2_INSPECTION or
            any(isinstance(x.get("perception"), dict) and x["perception"].get("schema_version") == V2_PERCEPTION
                for x in (ref, insp)))
