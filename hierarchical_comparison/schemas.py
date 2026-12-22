"""Versioned hierarchical comparison contract: panelsight.hierarchical_comparison.v1.

Additive. The legacy single-device contract (panelsight.comparison.v1) is untouched.
Observed boxes always come from inspection evidence; projected boxes are expected
geometry transformed from the Golden Reference and are never presented as observations.
"""
from __future__ import annotations

import json
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "panelsight.hierarchical_comparison.v1"
ALGORITHM_VERSION = "panelsight.hierarchical_comparison.algorithm.1.1.0"


class Verdict(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"
    INCOMPLETE = "INCOMPLETE"
    ERROR = "ERROR"


DEFECT_CODES = (
    "MISSING_DEVICE", "EXTRA_DEVICE", "WRONG_DEVICE_TYPE", "MISSING_DEVICE_LABEL", "WRONG_DEVICE_LABEL",
    "SWAPPED_DEVICE_LABELS", "MISSING_FERRULE", "EXTRA_FERRULE", "WRONG_FERRULE_ID", "WRONG_TERMINAL_POSITION",
    "SWAPPED_FERRULES", "FERRULE_WRONG_DEVICE", "FERRULE_WRONG_ROW",
)
REVIEW_CODES = (
    "UNREADABLE_DEVICE_LABEL", "UNREADABLE_FERRULE_ID", "OCR_CONFUSABLE", "AMBIGUOUS_DEVICE_MAPPING",
    "AMBIGUOUS_DEVICE_TYPE", "UNCERTAIN_FERRULE_ASSOCIATION", "UNCERTAIN_LABEL_ASSOCIATION",
    "UNCERTAIN_FERRULE_LOCALIZATION", "PARTIAL_VISIBILITY", "OCCLUSION", "UNRELIABLE_ALIGNMENT",
    "SUSPECTED_MISSING_FERRULE", "SUSPECTED_MISSING_DEVICE", "SUSPECTED_MISSING_DEVICE_LABEL",
    "SUSPECTED_EXTRA_FERRULE", "SUSPECTED_EXTRA_DEVICE", "SUSPECTED_FERRULE_DEVIATION",
    "SUSPECTED_LABEL_DEVIATION", "DUPLICATE_DETECTION", "DUPLICATE_DEVICE_LABEL", "DUPLICATE_FERRULE_ID",
    "CONFLICTING_VERIFICATION_EVIDENCE", "INCOMPLETE_INSPECTION_COVERAGE", "UNVERIFIED_SLOT_POSITIONS",
    "REFERENCE_INCOMPLETE", "IMAGE_QUALITY_WARNING", "EVIDENCE_NOT_VERIFIED", "COMPARISON_INCONCLUSIVE", "PERCEPTION_WARNING",
)
ERROR_CODES = (
    "INVALID_REFERENCE_METADATA", "INVALID_INSPECTION_METADATA", "REFERENCE_IDENTITY_MISMATCH",
    "REFERENCE_VERSION_MISMATCH", "REFERENCE_HASH_MISMATCH", "IMAGE_HASH_MISMATCH", "MISSING_EVIDENCE",
    "UNSUPPORTED_SCHEMA", "EVIDENCE_BINDING_MISMATCH", "INTEGRITY_FAILURE", "CONFIGURATION_MISMATCH",
    "CORRECTION_AUDIT_INVALID", "PERCEPTION_ERROR", "INVALID_ATTESTATION", "COMPARISON_INTERNAL_ERROR",
)
CATEGORY_OF: dict[str, str] = {**{c: "defect" for c in DEFECT_CODES}, **{c: "review" for c in REVIEW_CODES},
                               **{c: "error" for c in ERROR_CODES}, "WRONG_DEVICE_ID": "defect",
                               "INSPECTION_INCOMPLETE": "incomplete"}

SlotStatus = Literal[
    "MATCH", "MATCH_PROVISIONAL", "EMPTY_AS_EXPECTED", "WRONG_FERRULE_ID", "WRONG_TERMINAL_POSITION",
    "SWAPPED_FERRULES", "FERRULE_WRONG_DEVICE", "FERRULE_WRONG_ROW", "RELOCATED_ELSEWHERE", "MISSING_FERRULE",
    "SUSPECTED_MISSING_FERRULE", "EXTRA_FERRULE", "SUSPECTED_EXTRA_FERRULE", "UNREADABLE_FERRULE_ID",
    "SUSPECTED_DEVIATION", "DUPLICATE_DETECTION", "UNCERTAIN", "REFERENCE_INCOMPLETE", "NOT_COMPARED",
]
LabelStatus = Literal[
    "CORRECT", "CORRECT_NO_LABEL", "WRONG", "SWAPPED", "MISSING", "SUSPECTED_MISSING", "UNREADABLE",
    "OCR_CONFUSABLE", "UNCERTAIN_ASSOCIATION", "REFERENCE_UNRELIABLE", "CONFLICTING_EVIDENCE", "NOT_COMPARED",
]
CorrespondenceStatus = Literal["matched", "ambiguous", "unmatched_reference", "unmatched_inspection"]
TextSource = Literal["primary", "human_correction", "adaptive_verification", "none"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Finding(_Strict):
    finding_id: str
    code: str
    category: Literal["defect", "review", "error", "incomplete"]
    evidence: Literal["confirmed", "suspected", "uncertain", "integrity"]
    reason_code: str
    message: str
    reference_device_obs_id: str | None = None
    reference_device_key: str | None = None
    inspection_device_obs_id: str | None = None
    row: Literal["upper", "lower", "label", "device", "global"] = "global"
    slot_ids: list[str] = Field(default_factory=list)
    expected_value: str | None = None
    observed_value: str | None = None
    expected_obs_ids: list[str] = Field(default_factory=list)
    observed_obs_ids: list[str] = Field(default_factory=list)
    expected_box_px: list[int] | None = Field(None, description="Reference image coordinates")
    observed_box_px: list[int] | None = Field(None, description="Inspection image coordinates, observed")
    projected_expected_box_px: list[int] | None = Field(None, description="Inspection coordinates, projected")
    related_finding_ids: list[str] = Field(default_factory=list)
    supporting_evidence: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _category(self):
        expected = CATEGORY_OF.get(self.code)
        if expected is None:
            raise ValueError(f"Unknown finding code {self.code!r}")
        if expected != self.category:
            raise ValueError(f"Finding {self.code} must have category {expected}")
        if (self.category == "defect") != (self.evidence == "confirmed"):
            raise ValueError("Only confirmed evidence can produce a defect")
        if self.category == "error" and self.evidence != "integrity":
            raise ValueError("Errors carry integrity evidence")
        return self


class ExpectedFerrule(_Strict):
    obs_id: str
    text: str | None
    status: str
    reliable: bool
    box_px: list[int] | None = None
    outcome: Literal["matched", "relocated", "missing", "suspected_missing", "replaced", "unverified",
                     "not_compared"] = "not_compared"
    matched_observed_obs_id: str | None = None


class ObservedFerrule(_Strict):
    obs_id: str
    text: str | None
    status: str
    text_source: TextSource = "primary"
    human_corrected: bool = False
    ocr_reliable: bool
    box_px: list[int] | None = None
    association_status: str
    localization_status: str
    placement: Literal["verified", "provisional", "uncertain", "none"]
    verdict: Verdict = Verdict.REVIEW
    matched_expected_obs_id: str | None = None
    finding_ids: list[str] = Field(default_factory=list)


class SlotComparison(_Strict):
    slot_id: str
    row: Literal["upper", "lower"]
    position_index: int
    verification_status: Literal["admin_confirmed", "geometry_verified", "provisional"]
    capacity: int | None = None
    expected_ferrule_count: int | None = None
    expected: list[ExpectedFerrule] = Field(default_factory=list)
    observed: list[ObservedFerrule] = Field(default_factory=list)
    projected_expected_box_px: list[int] | None = None
    projected_inside_image: bool = False
    status: SlotStatus
    verdict: Verdict
    finding_ids: list[str] = Field(default_factory=list)


class RowComparison(_Strict):
    row: Literal["upper", "lower"]
    slot_source: str
    row_visibility_reference: str | None = None
    row_visibility_inspection: str | None = None
    slots: list[SlotComparison] = Field(default_factory=list)


class LabelComparison(_Strict):
    status: LabelStatus
    expected_text: str | None = None
    observed_text: str | None = None
    expected_obs_id: str | None = None
    observed_obs_id: str | None = None
    expected_box_px: list[int] | None = None
    observed_box_px: list[int] | None = None
    text_source: TextSource = "none"
    human_corrected: bool = False
    verdict: Verdict
    finding_ids: list[str] = Field(default_factory=list)


class CostBreakdown(_Strict):
    position: float
    size: float
    neighbours: float
    type_mismatch: float
    total: float


class DeviceCorrespondence(_Strict):
    reference_device_obs_id: str | None = None
    reference_device_key: str | None = None
    inspection_device_obs_id: str | None = None
    status: CorrespondenceStatus
    reliable: bool
    cost: CostBreakdown | None = None
    margin: float | None = None
    label_corroboration: Literal["agrees", "disagrees", "unavailable"] = "unavailable"
    reasons: list[str] = Field(default_factory=list)


class DeviceComparison(_Strict):
    reference_device_obs_id: str | None = None
    reference_device_key: str | None = None
    inspection_device_obs_id: str | None = None
    expected_device_type: str | None = None
    observed_device_type: str | None = None
    correspondence_status: CorrespondenceStatus
    modelled_in_reference: bool = False
    expected_box_px: list[int] | None = None
    observed_box_px: list[int] | None = None
    projected_expected_box_px: list[int] | None = None
    label: LabelComparison
    upper: RowComparison | None = None
    lower: RowComparison | None = None
    verdict: Verdict
    finding_ids: list[str] = Field(default_factory=list)


class UnmatchedObservation(_Strict):
    obs_id: str
    inspection_device_obs_id: str | None = None
    row: str | None = None
    text: str | None = None
    box_px: list[int] | None = None
    reason: str
    finding_ids: list[str] = Field(default_factory=list)


class AlignmentResult(_Strict):
    method: Literal["similarity_from_devices", "similarity_ocr_tiebreak", "single_device", "none"]
    reliable: bool
    scale: float | None = None
    rotation_deg: float | None = None
    translation: list[float] | None = None
    inliers: int = 0
    reference_devices: int = 0
    inspection_devices: int = 0
    rms_residual: float | None = None
    hypotheses_evaluated: int = 0
    reasons: list[str] = Field(default_factory=list)
    note: str = "Geometric quality values are diagnostics, not calibrated probabilities."


class IdentityInfo(_Strict):
    golden_reference_id: str | None = None
    golden_reference_version: int | None = None
    project_id: str | None = None
    device_class: str | None = None
    inspection_id: str | None = None
    panel_id: str | None = None
    attempt_number: int | None = None


class EvidenceDigests(_Strict):
    reference_metadata_sha256: str | None = None
    reference_metadata_digest_verified: bool = False
    inspection_metadata_sha256: str | None = None
    reference_image_sha256: str | None = None
    inspection_image_sha256: str | None = None
    reference_perception_sha256: str | None = None
    inspection_perception_sha256: str | None = None
    reference_spatial_sha256: str | None = None
    inspection_spatial_sha256: str | None = None
    reference_spatial_bound_to: Literal["original", "reviewed"] | None = None
    inspection_spatial_bound_to: Literal["original", "reviewed"] | None = None
    slot_model_sha256: str | None = None
    slot_model_quality: str | None = None
    spatial_config_sha256: str | None = None
    reference_verification_sha256: str | None = None
    inspection_verification_sha256: str | None = None
    attestation_sha256: list[str] = Field(default_factory=list)
    reference_corrections: int = 0
    inspection_corrections: int = 0


class Summary(_Strict):
    reference_devices: int = 0
    inspection_devices: int = 0
    matched_devices: int = 0
    ambiguous_devices: int = 0
    unmatched_reference_devices: int = 0
    unmatched_inspection_devices: int = 0
    devices_pass: int = 0
    devices_fail: int = 0
    devices_review: int = 0
    slots: int = 0
    slots_pass: int = 0
    slots_fail: int = 0
    slots_review: int = 0
    labels_correct: int = 0
    defects: int = 0
    review_findings: int = 0
    errors: int = 0
    defects_by_code: dict[str, int] = Field(default_factory=dict)
    review_by_code: dict[str, int] = Field(default_factory=dict)


class ProcessingMetrics(_Strict):
    total_ms: float = 0.0
    validation_ms: float = 0.0
    correspondence_ms: float = 0.0
    matching_ms: float = 0.0
    decision_ms: float = 0.0
    additional_ai_requests: Literal[0] = 0


class HierarchicalComparisonResult(_Strict):
    schema_version: Literal["panelsight.hierarchical_comparison.v1"] = SCHEMA_VERSION
    comparison_id: str
    fingerprint: str
    created_at: str
    revision: int = Field(default=1, ge=1)
    algorithm_version: str = ALGORITHM_VERSION
    config_version: str
    config_sha256: str
    status: Verdict
    status_reason: str
    identity: IdentityInfo = Field(default_factory=IdentityInfo)
    evidence: EvidenceDigests = Field(default_factory=EvidenceDigests)
    alignment: AlignmentResult | None = None
    correspondences: list[DeviceCorrespondence] = Field(default_factory=list)
    devices: list[DeviceComparison] = Field(default_factory=list)
    unmatched_observations: list[UnmatchedObservation] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    summary: Summary = Field(default_factory=Summary)
    metrics: ProcessingMetrics = Field(default_factory=ProcessingMetrics)
    decision_made_by: Literal["deterministic_rules"] = "deterministic_rules"

    @model_validator(mode="after")
    def _consistency(self):
        ids = [f.finding_id for f in self.findings]
        if len(ids) != len(set(ids)):
            raise ValueError("Finding identifiers must be unique")
        known = set(ids)
        referenced = [*(i for d in self.devices for i in d.finding_ids), *(i for d in self.devices for i in d.label.finding_ids),
                      *(i for d in self.devices for r in (d.upper, d.lower) if r for s in r.slots for i in s.finding_ids),
                      *(i for o in self.unmatched_observations for i in o.finding_ids),
                      *(i for f in self.findings for i in f.related_finding_ids)]
        if any(i not in known for i in referenced):
            raise ValueError("A record references an unknown finding")
        expected = expected_status(self)
        if self.status != expected:
            raise ValueError(f"status {self.status.value} contradicts the records (expected {expected.value})")
        if self.summary != compute_summary(self):
            raise ValueError("Summary contradicts the detailed records")
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def substantive_dict(self) -> dict[str, Any]:
        """Result without run-time-only fields (timestamp, measured latency)."""
        data = self.to_dict()
        data.pop("created_at", None)
        data.pop("metrics", None)
        return data

    def defects(self) -> list[Finding]:
        return [f for f in self.findings if f.category == "defect"]

    def review_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.category == "review"]

    @property
    def review_issues(self):
        return self.review_findings()

    @property
    def errors(self):
        return [f for f in self.findings if f.category == "error"]


def expected_status(result: HierarchicalComparisonResult) -> Verdict:
    if result.schema_version == "panelsight.hierarchical_comparison.v4":
        from inspection_engine.quality_policy import decision
        cats = {f.category for f in result.findings}
        return Verdict(decision(error="error" in cats, defect="defect" in cats or any(d.verdict == Verdict.FAIL for d in result.devices),
                                complete=bool(result.devices) and "incomplete" not in cats and all(d.verdict == Verdict.PASS for d in result.devices)))
    cats = {f.category for f in result.findings}
    if "error" in cats:
        return Verdict.ERROR
    if "defect" in cats or any(d.verdict == Verdict.FAIL for d in result.devices):
        return Verdict.FAIL
    if "review" in cats or "incomplete" in cats or not result.devices or any(d.verdict != Verdict.PASS for d in result.devices):
        return Verdict.INCOMPLETE if result.schema_version == "panelsight.hierarchical_comparison.v3" else Verdict.REVIEW
    return Verdict.PASS


def compute_summary(result: HierarchicalComparisonResult) -> Summary:
    slots = [s for d in result.devices for r in (d.upper, d.lower) if r for s in r.slots]
    by = lambda cat: dict(sorted(__import__("collections").Counter(f.code for f in result.findings if f.category == cat).items()))
    cs = [c.status for c in result.correspondences]
    summary_type = Summary
    extra = {}
    if getattr(result, "schema_version", None) in ("panelsight.hierarchical_comparison.v3", "panelsight.hierarchical_comparison.v4"):
        from .schemas_v3 import SummaryV3
        summary_type = SummaryV3
        extra = {"devices_incomplete": sum(d.verdict == Verdict.INCOMPLETE for d in result.devices),
                 "slots_incomplete": sum(s.verdict == Verdict.INCOMPLETE for s in slots),
                 "incomplete_findings": sum(f.category == "incomplete" for f in result.findings)}
    values = dict(**extra,
        reference_devices=sum(1 for d in result.devices if d.reference_device_obs_id),
        inspection_devices=sum(1 for d in result.devices if d.inspection_device_obs_id),
        matched_devices=cs.count("matched"), ambiguous_devices=cs.count("ambiguous"),
        unmatched_reference_devices=cs.count("unmatched_reference"),
        unmatched_inspection_devices=cs.count("unmatched_inspection"),
        devices_pass=sum(d.verdict == Verdict.PASS for d in result.devices),
        devices_fail=sum(d.verdict == Verdict.FAIL for d in result.devices),
        devices_review=sum(d.verdict == Verdict.REVIEW for d in result.devices),
        slots=len(slots), slots_pass=sum(s.verdict == Verdict.PASS for s in slots),
        slots_fail=sum(s.verdict == Verdict.FAIL for s in slots),
        slots_review=sum(s.verdict == Verdict.REVIEW for s in slots),
        labels_correct=sum(d.label.status in ("CORRECT", "CORRECT_NO_LABEL") for d in result.devices),
        defects=sum(f.category == "defect" for f in result.findings),
        review_findings=sum(f.category == "review" for f in result.findings),
        errors=sum(f.category == "error" for f in result.findings),
        defects_by_code=by("defect"), review_by_code=by("review"))
    return summary_type(**{k: v for k, v in values.items() if k in summary_type.model_fields})
