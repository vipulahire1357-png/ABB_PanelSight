"""Core domain models for inspections."""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from .observation import ObservationDocument

BBox = list[int]  # [x1, y1, x2, y2] in original-image pixels unless stated otherwise


class Verdict(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"
    ERROR = "ERROR"


class ExecutionState(str, Enum):
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Severity(str, Enum):
    FAIL = "FAIL"
    REVIEW = "REVIEW"
    ERROR = "ERROR"
    INFO = "INFO"


class RoiType(str, Enum):
    DEVICE = "device"
    DEVICE_ID = "device_id"
    UPPER_TERMINAL_ROW = "upper_terminal_row"
    LOWER_TERMINAL_ROW = "lower_terminal_row"
    FERRULE = "ferrule"
    SUSPECTED_MISMATCH = "suspected_mismatch"
    GENERAL = "general"


ROW_ROI_TYPES = {RoiType.UPPER_TERMINAL_ROW, RoiType.LOWER_TERMINAL_ROW}
SUPPLEMENTARY_ROI_TYPES = {RoiType.SUSPECTED_MISMATCH, RoiType.GENERAL}


class IssueCode(str, Enum):
    INCORRECT_DEVICE = "INCORRECT_DEVICE"
    INCORRECT_DEVICE_ID = "INCORRECT_DEVICE_ID"
    MISSING_DEVICE_EVIDENCE = "MISSING_DEVICE_EVIDENCE"
    INCORRECT_FERRULE = "INCORRECT_FERRULE"
    MISSING_FERRULE_EVIDENCE = "MISSING_FERRULE_EVIDENCE"
    EXTRA_FERRULE = "EXTRA_FERRULE"
    DUPLICATE_FERRULE = "DUPLICATE_FERRULE"
    INCORRECT_TERMINAL_ASSIGNMENT = "INCORRECT_TERMINAL_ASSIGNMENT"
    INCORRECT_POSITION = "INCORRECT_POSITION"
    INCORRECT_SEQUENCE = "INCORRECT_SEQUENCE"
    INCORRECT_ORIENTATION = "INCORRECT_ORIENTATION"
    ORIENTATION_UNVERIFIED = "ORIENTATION_UNVERIFIED"
    TERMINAL_UNVERIFIED = "TERMINAL_UNVERIFIED"
    UNREADABLE_LABEL = "UNREADABLE_LABEL"
    CONFLICTING_OBSERVATIONS = "CONFLICTING_OBSERVATIONS"
    INCOMPLETE_COVERAGE = "INCOMPLETE_COVERAGE"
    CANDIDATE_COUNT_MISMATCH = "CANDIDATE_COUNT_MISMATCH"
    SEQUENCE_UNVERIFIED = "SEQUENCE_UNVERIFIED"
    REFERENCE_NOT_APPROVED = "REFERENCE_NOT_APPROVED"
    IMAGE_QUALITY = "IMAGE_QUALITY"
    INVALID_MODEL_RESPONSE = "INVALID_MODEL_RESPONSE"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    REQUEST_TIMEOUT = "REQUEST_TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    CANCELLED = "CANCELLED"
    DEADLINE_EXCEEDED = "DEADLINE_EXCEEDED"
    SIMULATED_RESULT = "SIMULATED_RESULT"
    NOT_A_FERRULE = "NOT_A_FERRULE"
    SUPPLEMENTARY_OBSERVATION = "SUPPLEMENTARY_OBSERVATION"


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_id: Optional[str] = None
    crop_id: Optional[str] = None
    mark: Optional[int] = None
    candidate_id: Optional[str] = None
    bbox_xyxy_px: Optional[BBox] = None
    file: Optional[str] = None


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: IssueCode
    severity: Severity
    message: str
    check_id: Optional[str] = None
    evidence: list[Evidence] = Field(default_factory=list)


class QualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    width_px: int
    height_px: int
    blur_score: float
    glare_ratio: float
    mean_brightness: float
    warnings: list[str] = Field(default_factory=list)


class ImageRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_id: str
    file_name: str
    source_path: str
    sha256: str
    width_px: int
    height_px: int
    quality: Optional[QualityReport] = None


class Roi(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roi_id: str
    source_image_id: str
    roi_type: RoiType
    bbox_xyxy_px: BBox
    padding_px: int = 0
    source: Literal["manual", "auto_opencv", "auto_vision", "template"] = "manual"
    status: Literal["ready", "invalid", "rejected"] = "ready"

    @field_validator("bbox_xyxy_px")
    @classmethod
    def _bbox(cls, v: BBox) -> BBox:
        if len(v) != 4 or v[2] <= v[0] or v[3] <= v[1]:
            raise ValueError(f"Invalid bbox {v}")
        return [int(x) for x in v]


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str
    image_id: str
    roi_id: str
    kind: Literal["device", "device_id_label", "ferrule"]
    bbox_xyxy_px: BBox
    source: Literal["manual", "opencv", "vision", "roi"]


class Mark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mark: int = Field(ge=1)
    candidate_id: str
    bbox_xyxy_px: BBox          # original image coordinates
    bbox_crop_px: BBox          # coordinates in the transmitted crop


class CropRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop_id: str
    source_image_id: str
    roi_ids: list[str]
    roi_type: str
    bbox_xyxy_px: BBox
    padding_px: int
    scale: float
    sent_size_px: list[int]
    marks: list[Mark]
    mark_mode: Literal["visual", "coordinates"]
    status: Literal["ready", "invalid"] = "ready"
    crop_file: Optional[str] = None
    marked_crop_file: Optional[str] = None
    quality: Optional[QualityReport] = None


ObservationStatus = Literal["READABLE", "UNREADABLE", "NOT_VISIBLE", "NOT_A_FERRULE"]
IssueKind = Literal["GLARE", "BLUR", "OCCLUDED", "OUT_OF_FRAME", "PARTIAL", "LOW_RESOLUTION", "OTHER"]
Orientation = Literal["UPRIGHT", "ROTATED_90", "ROTATED_180", "ROTATED_270", "UNKNOWN"]


class CandidateObservation(BaseModel):
    """Validated model observation bound to a physical candidate."""
    model_config = ConfigDict(extra="forbid")
    candidate_id: str
    crop_id: str
    mark: int
    status: ObservationStatus
    detected_label: Optional[str]
    terminal_label: Optional[str]
    orientation: Orientation
    issue: Optional[IssueKind]


class CheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_id: str
    check_type: Literal["device_type", "device_id", "ferrule_label", "terminal_assignment", "position",
                        "sequence", "orientation", "coverage", "count", "conflict", "reference_approval"]
    row_id: Optional[str] = None
    position: Optional[int] = None
    terminal_id: Optional[str] = None
    expected: Optional[str] = None
    detected: Optional[str] = None
    result: Literal["MATCH", "MISMATCH", "REVIEW", "NOT_EVALUATED"]
    issue_codes: list[IssueCode] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class RequestMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str
    correlation_id: str
    crop_id: str
    status: str
    attempts: int
    latency_s: float
    queue_wait_s: float
    retry_delay_s: float
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    thinking_tokens: Optional[int] = None
    error: Optional[str] = None


class HumanReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_id: str
    inspection_id: str
    reviewer_id: str
    reviewed_at: str
    reason: str = Field(min_length=3, max_length=2000)
    disposition: Literal["ACCEPT", "REJECT", "REWORK_AND_REINSPECT", "RECAPTURE_REQUIRED"]
    authorized: bool
    simulated: bool = False


class InspectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str = "panelsight.inspection.v1"
    app_version: str
    inspection_id: str
    job_fingerprint: str
    operator_id: str
    project_id: str
    panel_id: str
    created_at: str
    completed_at: Optional[str] = None
    app_mode: str
    simulated: bool
    provider: str
    model: str
    prompt_version: str
    prompt_hash: str
    reference_id: str
    reference_revision: str
    reference_hash: str
    reference_approved: bool
    execution_state: ExecutionState
    verdict: Verdict
    release_authorized: bool
    verdict_reasons: list[str] = Field(default_factory=list)
    images: list[ImageRecord] = Field(default_factory=list)
    rois: list[Roi] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    crops: list[CropRecord] = Field(default_factory=list)
    observations: list[CandidateObservation] = Field(default_factory=list)
    observation_document: Optional[ObservationDocument] = None
    checks: list[CheckResult] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    request_metrics: list[RequestMetric] = Field(default_factory=list)
    timings: dict[str, float] = Field(default_factory=dict)
    cache: dict[str, Any] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)
    reviews: list[HumanReview] = Field(default_factory=list)
    output_dir: Optional[str] = None
