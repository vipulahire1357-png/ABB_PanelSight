"""Current comparison contract. Earlier contracts remain available for audit."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, WithJsonSchema, model_validator

from .schemas import Verdict, _Strict
from .schemas_v2 import HierarchicalComparisonResultV2

SCHEMA_VERSION_V3 = "panelsight.hierarchical_comparison.v3"
ALGORITHM_VERSION_V3 = "panelsight.hierarchical_comparison.algorithm.3.0.0"
ESSENTIAL_DEFECTS = frozenset({"WRONG_DEVICE_ID", "MISSING_DEVICE_LABEL", "WRONG_FERRULE_ID",
    "SWAPPED_FERRULES", "WRONG_TERMINAL_POSITION", "MISSING_FERRULE", "EXTRA_FERRULE",
    "MISSING_DEVICE", "EXTRA_DEVICE"})


class SummaryV3(_Strict):
    reference_devices: int = 0
    inspection_devices: int = 0
    matched_devices: int = 0
    ambiguous_devices: int = 0
    unmatched_reference_devices: int = 0
    unmatched_inspection_devices: int = 0
    devices_pass: int = 0
    devices_fail: int = 0
    slots: int = 0
    slots_pass: int = 0
    slots_fail: int = 0
    labels_correct: int = 0
    defects: int = 0
    errors: int = 0
    defects_by_code: dict[str, int] = Field(default_factory=dict)
    devices_incomplete: int = 0
    slots_incomplete: int = 0
    incomplete_findings: int = 0


class WiringSummaryV3(_Strict):
    rows: int = 0
    rows_match: int = 0
    rows_mismatch: int = 0
    rows_not_compared: int = 0
    rows_positive_path: int = 0
    ferrules_expected: int = 0
    ferrules_observed: int = 0
    ferrules_matched: int = 0
    rows_incomplete: int = 0


class HierarchicalComparisonResultV3(HierarchicalComparisonResultV2):
    schema_version: Literal["panelsight.hierarchical_comparison.v3"] = SCHEMA_VERSION_V3  # type: ignore[assignment]
    algorithm_version: str = ALGORITHM_VERSION_V3
    status: Annotated[Verdict, WithJsonSchema({"type": "string", "enum": ["PASS", "FAIL", "INCOMPLETE", "ERROR"]})]
    summary: SummaryV3 = Field(default_factory=SummaryV3)
    wiring_summary: WiringSummaryV3 = Field(default_factory=WiringSummaryV3)

    @model_validator(mode="after")
    def _classifications(self):
        if any(f.category == "review" or (f.category == "defect" and f.code not in ESSENTIAL_DEFECTS)
               for f in self.findings):
            raise ValueError("Current comparisons contain only confirmed defects or incomplete/error evidence")
        verdicts = [self.status, *(d.verdict for d in self.devices), *(d.label.verdict for d in self.devices)]
        verdicts.extend(s.verdict for d in self.devices for r in (d.upper, d.lower) if r for s in r.slots)
        verdicts.extend(o.verdict for d in self.devices for r in (d.upper, d.lower) if r for s in r.slots for o in s.observed)
        verdicts.extend(r.verdict for d in self.wiring for r in (d.upper, d.lower))
        verdicts.extend(f.verdict for d in self.wiring for r in (d.upper, d.lower) for f in r.ferrules)
        if Verdict.REVIEW in verdicts or any(r.status == "REVIEW" for d in self.wiring for r in (d.upper, d.lower)):
            raise ValueError("Review classifications are not valid in the current contract")
        return self
