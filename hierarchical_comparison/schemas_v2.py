"""panelsight.hierarchical_comparison.v2 - Phase 5 result contract.

A strict extension of v1 (subclass): every v1 consumer that checks
``isinstance(report, HierarchicalComparisonResult)`` keeps working. v1 records are never
re-serialized as v2, so stored v1 digests remain valid. New content:

- ``wiring``: per device and row, expected/observed counts and sequences, per-ferrule
  device-relative deviations, tolerances, match status and the reasons for each match.
- ``diagnostics``: informational records that never change a verdict (for example mild
  image-quality warnings). They are not operator-facing defects.
- ``signature`` / ``wiring_evidence``: identities of the approved wiring signature, the
  wiring configuration and optional absence verification evidence.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from pydantic import Field, model_validator

from .schemas import HierarchicalComparisonResult, Verdict, _Strict

SCHEMA_VERSION_V2 = "panelsight.hierarchical_comparison.v2"
ALGORITHM_VERSION_V2 = "panelsight.hierarchical_comparison.algorithm.2.1.0"

FerruleStatus = Literal[
    "MATCH", "WRONG_FERRULE_ID", "SWAPPED_FERRULES", "WRONG_TERMINAL_POSITION", "FERRULE_WRONG_ROW",
    "FERRULE_WRONG_DEVICE", "RELOCATED_ELSEWHERE", "REPLACED", "MISSING_FERRULE", "SUSPECTED_MISSING_FERRULE",
    "EXTRA_FERRULE", "SUSPECTED_EXTRA_FERRULE", "UNREADABLE_FERRULE_ID", "OCCLUSION", "OCR_CONFUSABLE",
    "POSITION_DEVIATION", "DUPLICATE_DETECTION", "UNCERTAIN", "NOT_COMPARED",
]
RowStatus = Literal["MATCH", "MISMATCH", "REVIEW", "INCOMPLETE", "NOT_COMPARED"]


class WiringCheck(_Strict):
    name: str
    passed: bool | None
    observed: Any = None
    limit: Any = None
    detail: str | None = None


class FerruleWiring(_Strict):
    position_id: str | None = None
    expected_obs_id: str | None = None
    expected_text: str | None = None
    observed_obs_id: str | None = None
    observed_text: str | None = None
    text_source: Literal["primary", "human_correction", "adaptive_verification", "none"] = "none"
    ocr_reliable: bool | None = None
    expected_u: float | None = None
    expected_v: float | None = None
    observed_u: float | None = None
    observed_v: float | None = None
    du: float | None = None
    dv: float | None = None
    tol_u: float | None = None
    tol_v: float | None = None
    within_tolerance: bool | None = None
    association: str | None = None
    association_basis: str | None = None
    status: FerruleStatus
    verdict: Verdict
    observed_box_px: list[int] | None = None
    projected_expected_box_px: list[int] | None = None
    match_reasons: list[str] = Field(default_factory=list)
    finding_ids: list[str] = Field(default_factory=list)


class RowWiring(_Strict):
    row: Literal["upper", "lower"]
    completeness_expected: Literal["complete", "empty", "unresolved"]
    row_visibility_inspection: str | None = None
    expected_count: int
    observed_count: int
    expected_sequence: list[str | None] = Field(default_factory=list)
    observed_sequence: list[str | None] = Field(default_factory=list)
    path: Literal["positive", "detailed", "not_compared"]
    row_offset_u: float = 0.0
    terminal_basis: str = "none"
    status: RowStatus
    verdict: Verdict
    checks: list[WiringCheck] = Field(default_factory=list)
    ferrules: list[FerruleWiring] = Field(default_factory=list)
    projected_region_px: list[int] | None = None
    finding_ids: list[str] = Field(default_factory=list)


class DeviceWiring(_Strict):
    reference_device_key: str
    reference_device_obs_id: str
    inspection_device_obs_id: str | None = None
    upper: RowWiring
    lower: RowWiring


class Diagnostic(_Strict):
    code: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)


class SignatureRef(_Strict):
    signature_sha256: str
    approved_by: str
    approved_at: str
    tolerance_config_sha256: str
    calibration_sha256: str | None = None
    devices: int


class WiringEvidence(_Strict):
    wiring_config_sha256: str
    hierarchical_config_sha256: str
    absence_verification_sha256: str | None = None
    absence_decisions_used: int = 0


class WiringSummary(_Strict):
    rows: int = 0
    rows_match: int = 0
    rows_mismatch: int = 0
    rows_review: int = 0
    rows_not_compared: int = 0
    rows_positive_path: int = 0
    ferrules_expected: int = 0
    ferrules_observed: int = 0
    ferrules_matched: int = 0


def wiring_summary(wiring: list[DeviceWiring], *, modern=False) -> WiringSummary:
    rows = [r for d in wiring for r in (d.upper, d.lower)]
    c = Counter(r.status for r in rows)
    summary_type = WiringSummary
    extra = {}
    if modern:
        from .schemas_v3 import WiringSummaryV3
        summary_type = WiringSummaryV3
        extra = {"rows_incomplete": c["INCOMPLETE"]}
    values = dict(**extra, rows=len(rows), rows_match=c["MATCH"], rows_mismatch=c["MISMATCH"], rows_review=c["REVIEW"],
                         rows_not_compared=c["NOT_COMPARED"], rows_positive_path=sum(r.path == "positive" for r in rows),
                         ferrules_expected=sum(r.expected_count for r in rows),
                         ferrules_observed=sum(r.observed_count for r in rows),
                         ferrules_matched=sum(f.status == "MATCH" for r in rows for f in r.ferrules))
    return summary_type(**{k: v for k, v in values.items() if k in summary_type.model_fields})


class HierarchicalComparisonResultV2(HierarchicalComparisonResult):
    schema_version: Literal["panelsight.hierarchical_comparison.v2"] = SCHEMA_VERSION_V2  # type: ignore[assignment]
    algorithm_version: str = ALGORITHM_VERSION_V2
    signature: SignatureRef | None = None
    wiring_evidence: WiringEvidence | None = None
    wiring: list[DeviceWiring] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    wiring_summary: WiringSummary = Field(default_factory=WiringSummary)

    @model_validator(mode="after")
    def _wiring_consistency(self):
        known = {f.finding_id for f in self.findings}
        refs = [i for d in self.wiring for r in (d.upper, d.lower) for i in [*r.finding_ids, *(x for f in r.ferrules for x in f.finding_ids)]]
        if any(i not in known for i in refs):
            raise ValueError("A wiring record references an unknown finding")
        devices = {d.reference_device_key: d for d in self.devices if d.reference_device_key}
        for w in self.wiring:
            dev = devices.get(w.reference_device_key)
            if dev is None:
                raise ValueError("Wiring record without a device comparison")
            rows = (w.upper, w.lower)
            if dev.verdict == Verdict.PASS and any(r.status != "MATCH" or r.verdict != Verdict.PASS for r in rows):
                raise ValueError("A passing device requires two matching rows")
            for r in rows:
                cats = {f.category for f in self.findings if f.finding_id in set(r.finding_ids)}
                if r.status == "MATCH" and (cats & {"defect", "review", "incomplete", "error"} or r.verdict != Verdict.PASS):
                    raise ValueError("A matching row cannot carry findings")
                if r.status == "MATCH" and any(f.status != "MATCH" for f in r.ferrules):
                    raise ValueError("A matching row requires matching ferrules")
        if self.wiring_summary != wiring_summary(self.wiring, modern=self.schema_version in ("panelsight.hierarchical_comparison.v3", "panelsight.hierarchical_comparison.v4")):
            raise ValueError("Wiring summary contradicts the wiring records")
        return self
