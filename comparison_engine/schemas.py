"""Versioned comparison result contract: panelsight.comparison.v1.

Comparison-specific models only. The Phase 1 perception schema is not modified.
"""
from __future__ import annotations

import json
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

COMPARISON_SCHEMA_VERSION = "panelsight.comparison.v1"
ALGORITHM_VERSION = "panelsight.comparison.algorithm.1.1.0"


class ComparisonStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"
    INCOMPLETE = "INCOMPLETE"
    ERROR = "ERROR"


# --------------------------------------------------------------------------------------
# Issue taxonomy (stable codes)
# --------------------------------------------------------------------------------------
DEFECT_CODES = (
    "WRONG_DEVICE_TYPE", "WRONG_DEVICE_ID", "WRONG_FERRULE_ID", "WRONG_FERRULE_POSITION",
    "SWAPPED_FERRULES", "MISSING_FERRULE", "EXTRA_FERRULE", "MISSING_DEVICE_LABEL",
)
REVIEW_CODES = (
    "UNREADABLE_DEVICE_ID", "AMBIGUOUS_DEVICE_ID", "UNREADABLE_FERRULE_ID", "AMBIGUOUS_DEVICE_TYPE",
    "AMBIGUOUS_FERRULE_ID", "AMBIGUOUS_CORRESPONDENCE", "UNASSIGNED_FERRULE", "INVALID_BOUNDING_BOX",
    "DUPLICATE_DETECTION", "PARTIAL_VISIBILITY", "OCCLUDED_OBSERVATION", "SUSPECTED_MISSING_FERRULE",
    "SUSPECTED_EXTRA_FERRULE", "UNRELIABLE_ALIGNMENT", "REFERENCE_INCOMPLETE", "IMAGE_QUALITY_WARNING",
    "UNRESOLVED_MANUAL_CORRECTION", "MULTIPLE_CANDIDATE_DEVICES", "DEVICE_NOT_DETECTED",
    "PERCEPTION_WARNING", "EVIDENCE_NOT_VERIFIED", "COMPARISON_INCONCLUSIVE", "INCOMPLETE_INSPECTION_COVERAGE",
)
ERROR_CODES = (
    "INVALID_REFERENCE_METADATA", "INVALID_INSPECTION_METADATA", "REFERENCE_IDENTITY_MISMATCH",
    "REFERENCE_VERSION_MISMATCH", "REFERENCE_HASH_MISMATCH", "IMAGE_HASH_MISMATCH", "MISSING_EVIDENCE",
    "UNSUPPORTED_SCHEMA", "STRUCTURAL_EVIDENCE_MODIFIED", "COMPARISON_INTERNAL_ERROR", "INTEGRITY_FAILURE",
)
CATEGORY_OF: dict[str, str] = {
    **{c: "defect" for c in DEFECT_CODES},
    **{c: "review" for c in REVIEW_CODES},
    **{c: "error" for c in ERROR_CODES},
    "INSPECTION_INCOMPLETE": "incomplete",
}
from inspection_engine.quality_policy import DEFECT_CODES as CANONICAL_DEFECT_CODES
CATEGORY_OF.update({c: "defect" for c in CANONICAL_DEFECT_CODES})

PositionStatus = Literal[
    "MATCH", "WRONG_FERRULE_ID", "WRONG_FERRULE_POSITION", "MISSING_FERRULE", "SUSPECTED_MISSING_FERRULE",
    "UNREADABLE_FERRULE_ID", "AMBIGUOUS_FERRULE_ID", "AMBIGUOUS_CORRESPONDENCE", "OCCLUDED_OBSERVATION",
    "DUPLICATE_DETECTION", "PARTIAL_VISIBILITY", "UNRESOLVED_MANUAL_CORRECTION", "REFERENCE_INCOMPLETE",
    "NOT_COMPARED", "COMPARISON_INCONCLUSIVE",
]
ObservedStatus = Literal[
    "EXTRA_FERRULE", "SUSPECTED_EXTRA_FERRULE", "DUPLICATE_DETECTION", "UNASSIGNED_FERRULE",
    "INVALID_BOUNDING_BOX", "AMBIGUOUS_CORRESPONDENCE",
]
FieldStatus = Literal[
    "MATCH", "WRONG_DEVICE_TYPE", "WRONG_DEVICE_ID", "AMBIGUOUS_DEVICE_TYPE", "AMBIGUOUS_DEVICE_ID",
    "UNREADABLE_DEVICE_ID", "DEVICE_NOT_DETECTED", "UNRESOLVED_MANUAL_CORRECTION", "REFERENCE_INCOMPLETE",
    "COMPARISON_INCONCLUSIVE",
]
Level = Literal["reliable", "uncertain", "unavailable", "not_applicable"]

POSITION_DEFECT_STATUSES = {"WRONG_FERRULE_ID", "WRONG_FERRULE_POSITION", "MISSING_FERRULE"}
OBSERVED_DEFECT_STATUSES = {"EXTRA_FERRULE"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reliability(_Strict):
    presence: Level = "not_applicable"
    localization: Level = "not_applicable"
    ocr: Level = "not_applicable"
    correspondence: Level = "not_applicable"
    visibility: Level = "not_applicable"
    reasons: list[str] = Field(default_factory=list)


class IssueRecord(_Strict):
    issue_id: str
    code: str
    category: Literal["defect", "review", "error", "incomplete"]
    evidence: Literal["confirmed", "suspected", "uncertain", "unavailable", "integrity"]
    message: str
    row: Literal["upper", "lower", "unassigned", "device", "device_id", "global"] = "global"
    position_index: int | None = None
    expected_obs_id: str | None = None
    observed_obs_id: str | None = None
    expected_label: str | None = None
    observed_label: str | None = None
    expected_box_px: list[int] | None = None
    observed_box_px: list[int] | None = None
    projected_expected_box_px: list[int] | None = None
    localization_unavailable_reason: str | None = None
    related_obs_ids: list[str] = Field(default_factory=list)
    related_issue_ids: list[str] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _category(self):
        expected = CATEGORY_OF.get(self.code)
        if expected is None:
            raise ValueError(f"Unknown comparison issue code {self.code!r}.")
        if expected != self.category:
            raise ValueError(f"Issue {self.code} must have category {expected}.")
        return self


class Correspondence(_Strict):
    method: str
    accepted: bool
    du_pitch: float | None = None
    dv_height: float | None = None
    size_log_ratio: float | None = None
    cost: float | None = None
    margin: float | None = None
    alternatives: list[dict[str, Any]] = Field(default_factory=list)
    reason: str


class PositionResult(_Strict):
    row: Literal["upper", "lower"]
    position_index: int
    expected_obs_id: str
    expected_label: str | None
    expected_box_px: list[int] | None
    observed_obs_id: str | None = None
    observed_label: str | None = None
    observed_box_px: list[int] | None = None
    projected_expected_box_px: list[int] | None = None
    status: PositionStatus
    label_comparison: Literal["match", "mismatch", "ocr_confusable", "not_compared"] = "not_compared"
    human_corrected: bool = False
    reliability: Reliability = Field(default_factory=Reliability)
    correspondence: Correspondence | None = None
    issue_ids: list[str] = Field(default_factory=list)
    explanation: str = ""


class ObservedResult(_Strict):
    row: Literal["upper", "lower", "unassigned"]
    observed_obs_id: str
    observed_label: str | None
    observed_box_px: list[int] | None
    status: ObservedStatus
    reliability: Reliability = Field(default_factory=Reliability)
    issue_ids: list[str] = Field(default_factory=list)
    explanation: str = ""
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class FieldComparison(_Strict):
    expected: str | None
    observed: str | None
    status: FieldStatus
    expected_obs_id: str | None = None
    observed_obs_id: str | None = None
    expected_box_px: list[int] | None = None
    observed_box_px: list[int] | None = None
    normalized_expected: str | None = None
    normalized_observed: str | None = None
    human_corrected: bool = False
    issue_ids: list[str] = Field(default_factory=list)
    explanation: str = ""


class RowSummary(_Strict):
    row: Literal["upper", "lower"]
    reference_state: str | None
    inspection_state: str | None
    reference_reliable: bool
    expected_count: int
    observed_count: int
    pitch: float | None
    ferrule_height: float | None
    matching_method: str
    gap_penalty: float
    total_cost: float | None
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class AlignmentInfo(_Strict):
    method: Literal["device_relative", "similarity", "homography", "none"]
    level: Literal[1, 2, 3]
    accepted: bool
    reliable: bool
    transform_ref_to_inspection: list[list[float]] | None = None
    geometric_quality: dict[str, Any] = Field(default_factory=dict)
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    note: str = "Geometric quality scores are diagnostics, not calibrated statistical confidence."


class LocalizationItem(_Strict):
    issue_id: str
    code: str
    image_role: Literal["inspection", "reference"]
    box_px: list[int]
    geometry_source: Literal["observed", "projected_expected", "reference_expected"]
    color_role: Literal["defect", "review", "context"]
    line_style: Literal["solid", "dashed"]
    obs_id: str | None = None
    label: str | None = None
    clipped: bool = False


class Summary(_Strict):
    expected_ferrules: int = 0
    observed_ferrules: int = 0
    matched_ferrules: int = 0
    wrong_ferrules: int = 0
    misplaced_ferrules: int = 0
    swap_groups: int = 0
    missing_ferrules: int = 0
    extra_ferrules: int = 0
    suspected_missing_ferrules: int = 0
    suspected_extra_ferrules: int = 0
    review_positions: int = 0
    review_observations: int = 0
    defects: int = 0
    review_issues: int = 0
    errors: int = 0


class EvidenceInfo(_Strict):
    reference_metadata_sha256: str | None = None
    reference_metadata_digest_verified: bool = False
    reference_image_sha256: str | None = None
    reference_image_verified: bool = False
    inspection_metadata_sha256: str | None = None
    inspection_image_sha256: str | None = None
    inspection_image_verified: bool = False
    inspection_evidence_sha256: str | None = None
    reference_evidence_sha256: str | None = None
    perception_source: str = "reviewed perception (audited against original perception)"


class Metrics(_Strict):
    total_comparison_ms: float = 0.0
    validation_ms: float = 0.0
    alignment_ms: float = 0.0
    matching_ms: float = 0.0
    registration_attempted: bool = False


class ComparisonResult(_Strict):
    schema_version: Literal["panelsight.comparison.v1"] = COMPARISON_SCHEMA_VERSION
    comparison_id: str
    fingerprint: str
    revision: int = 1
    created_at: str
    algorithm_version: str = ALGORITHM_VERSION
    config_version: str
    config_digest: str
    options: dict[str, Any] = Field(default_factory=dict)
    inspection_id: str | None = None
    golden_reference_id: str | None = None
    reference_version: int | None = None
    project_id: str | None = None
    project_name: str | None = None
    panel_id: str | None = None
    device_class: str | None = None
    attempt_number: int | None = None
    status: ComparisonStatus
    status_reason: str
    device: FieldComparison | None = None
    device_id: FieldComparison | None = None
    upper: list[PositionResult] = Field(default_factory=list)
    lower: list[PositionResult] = Field(default_factory=list)
    unmatched_observations: list[ObservedResult] = Field(default_factory=list)
    unassigned: list[ObservedResult] = Field(default_factory=list)
    rows: list[RowSummary] = Field(default_factory=list)
    defects: list[IssueRecord] = Field(default_factory=list)
    review_issues: list[IssueRecord] = Field(default_factory=list)
    errors: list[IssueRecord] = Field(default_factory=list)
    localization: list[LocalizationItem] = Field(default_factory=list)
    alignment: AlignmentInfo | None = None
    reference_quality: dict[str, Any] = Field(default_factory=dict)
    corrections: dict[str, Any] = Field(default_factory=dict)
    evidence: EvidenceInfo = Field(default_factory=EvidenceInfo)
    summary: Summary = Field(default_factory=Summary)
    metrics: Metrics = Field(default_factory=Metrics)

    @model_validator(mode="after")
    def _consistency(self):
        if any(i.category != "defect" for i in self.defects):
            raise ValueError("defects may only contain defect issues")
        if any(i.category != "review" for i in self.review_issues):
            raise ValueError("review_issues may only contain review issues")
        if any(i.category != "error" for i in self.errors):
            raise ValueError("errors may only contain error issues")
        ids = [i.issue_id for i in [*self.defects, *self.review_issues, *self.errors, *getattr(self, "incomplete_issues", [])]]
        if len(ids) != len(set(ids)):
            raise ValueError("issue identifiers must be unique")
        known = set(ids)
        for item in self.localization:
            if item.issue_id not in known:
                raise ValueError("localization item references an unknown issue")
            if not (item.box_px[0] < item.box_px[2] and item.box_px[1] < item.box_px[3]):
                raise ValueError("localization boxes must have positive area")
        for record in [*self.upper, *self.lower, *self.unmatched_observations, *self.unassigned]:
            if any(i not in known for i in record.issue_ids):
                raise ValueError("record references an unknown issue")
        expected_status = expected_overall_status(self)
        if self.status != expected_status:
            raise ValueError(f"status {self.status} contradicts records (expected {expected_status})")
        if self.summary != compute_summary(self):
            raise ValueError("summary counts contradict detailed records")
        return self

    # --- serialization helpers ----------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent, sort_keys=False)

    def substantive_dict(self) -> dict[str, Any]:
        """Result without run-time-only fields (timestamp, measured latency)."""
        data = self.to_dict()
        data.pop("created_at", None)
        data.pop("metrics", None)
        return data


def expected_overall_status(result: "ComparisonResult") -> ComparisonStatus:
    if result.schema_version == "panelsight.comparison.v3":
        from inspection_engine.quality_policy import decision
        return ComparisonStatus(decision(error=bool(result.errors), defect=bool(result.defects),
                                         complete=not result.incomplete_issues))
    if result.errors:
        return ComparisonStatus.ERROR
    if result.defects:
        return ComparisonStatus.FAIL
    if getattr(result, "incomplete_issues", []):
        return ComparisonStatus.INCOMPLETE
    if result.review_issues:
        return ComparisonStatus.REVIEW
    return ComparisonStatus.PASS


def compute_summary(result: "ComparisonResult") -> Summary:
    positions = [*result.upper, *result.lower]
    observed_rows = [o for o in result.unmatched_observations]
    count = lambda items, status: sum(1 for i in items if i.status == status)
    observed_total = sum(1 for p in positions if p.observed_obs_id) + len(observed_rows) + len(result.unassigned)
    review_positions = sum(1 for p in positions if p.status not in POSITION_DEFECT_STATUSES and p.status != "MATCH")
    review_observations = sum(1 for o in [*observed_rows, *result.unassigned] if o.status not in OBSERVED_DEFECT_STATUSES)
    summary_type, extra = Summary, {}
    if getattr(result, "schema_version", None) in ("panelsight.comparison.v2", "panelsight.comparison.v3"):
        from .schemas_v2 import SummaryV2
        summary_type = SummaryV2
        extra = {"incomplete_positions": review_positions, "incomplete_observations": review_observations,
                 "incomplete_findings": len(getattr(result, "incomplete_issues", []))}
    values = dict(**extra,
        expected_ferrules=len(positions),
        observed_ferrules=observed_total,
        matched_ferrules=count(positions, "MATCH"),
        wrong_ferrules=count(positions, "WRONG_FERRULE_ID"),
        misplaced_ferrules=count(positions, "WRONG_FERRULE_POSITION"),
        swap_groups=sum(1 for d in result.defects if d.code == "SWAPPED_FERRULES"),
        missing_ferrules=count(positions, "MISSING_FERRULE"),
        extra_ferrules=count(observed_rows, "EXTRA_FERRULE"),
        suspected_missing_ferrules=count(positions, "SUSPECTED_MISSING_FERRULE"),
        suspected_extra_ferrules=count(observed_rows, "SUSPECTED_EXTRA_FERRULE"),
        review_positions=review_positions,
        review_observations=review_observations,
        defects=len(result.defects),
        review_issues=len(result.review_issues),
        errors=len(result.errors),
    )
    return summary_type(**{k: v for k, v in values.items() if k in summary_type.model_fields})
