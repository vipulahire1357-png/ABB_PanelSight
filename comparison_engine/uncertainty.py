"""Effective observation reliability.

Separates presence, localization, OCR and visibility reliability. Model-reported fields are
treated as categorical evidence; no model confidence is interpreted as a probability.

A valid audited human label correction resolves OCR-specific uncertainty only. It never
resolves invalid boxes, occlusion, duplicate detections, row-assignment doubts, partial
visibility or alignment problems.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import ComparisonConfig
from .corrections import ObservationAudit
from .geometry import box_problem, center, iou
from statistics import median

from inspection_engine.issue_policy import perception_diagnostic

OCR_CODES = {
    "observation_unreadable", "observation_ambiguous", "verification_conflict", "verification_unresolved",
    "device_name_unreadable",
    "id_placeholder", "id_invalid_type", "id_coerced", "id_too_long", "non_ascii_text",
    "status_text_conflict", "status_corrected_null_id", "status_invalid",
}
LOCALIZATION_CODES = {"box_missing", "box_wrong_length", "box_non_numeric", "box_out_of_range",
                      "box_inverted_or_empty", "schema_violation", "malformed_record"}
DUPLICATE_CODES = {"duplicate_detection"}
STRUCTURAL_CODES = {"overlaps_device_id", "row_assignment_suspect", "unassigned_observation"}
INFO_CODES = {"box_clamped", "status_missing", "json_extracted_from_text", "verification_failed",
              "verification_not_possible_no_box", "verification_resolved", "verification_confirmed"}


@dataclass
class ObsReliability:
    presence: str
    localization: str
    ocr: str
    occluded: bool
    duplicate: bool
    structural: list[str]
    box_problem: str | None
    ocr_reason: str | None
    human_corrected: bool
    unaudited_change: bool
    reasons: list[str] = field(default_factory=list)

    @property
    def geometry_usable(self) -> bool:
        return self.box_problem is None


def spatial_flags(perception, width: int, height: int, config: ComparisonConfig) -> dict[str, list[str]]:
    """Recheck structural relationships even if the perception flags are incomplete."""
    flags: dict[str, set[str]] = {}
    valid = lambda o: o is not None and o.box_valid and box_problem(o.box_px, width, height) is None
    ferrules = [o for o in perception.ferrules() if valid(o)]
    if valid(perception.device) and valid(perception.device_id):
        x, y = center(perception.device_id.box_px)
        x0, y0, x1, y1 = perception.device.box_px
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            flags.setdefault(perception.device_id.obs_id, set()).add("device_id_outside_device")
    for i, first in enumerate(ferrules):
        for second in ferrules[i + 1:]:
            if iou(first.box_px, second.box_px) >= config.duplicate_iou:
                flags.setdefault(first.obs_id, set()).add("duplicate_detection")
                flags.setdefault(second.obs_id, set()).add("duplicate_detection")
    for row in ("upper", "lower"):
        items = [o for o in getattr(perception, row) if valid(o)]
        opposite = [o for o in getattr(perception, "lower" if row == "upper" else "upper") if valid(o)]
        for obs in items:
            y = center(obs.box_px)[1]
            if obs.row != row:
                flags.setdefault(obs.obs_id, set()).add("row_assignment_suspect")
            if valid(perception.device):
                device_y = center(perception.device.box_px)[1]
                if (row == "upper" and y > device_y) or (row == "lower" and y < device_y):
                    flags.setdefault(obs.obs_id, set()).add("row_assignment_suspect")
            if opposite:
                other_y = median(center(o.box_px)[1] for o in opposite)
                if (row == "upper" and y >= other_y) or (row == "lower" and y <= other_y):
                    flags.setdefault(obs.obs_id, set()).add("row_assignment_suspect")
            if valid(perception.device_id) and iou(obs.box_px, perception.device_id.box_px) >= config.duplicate_iou:
                flags.setdefault(obs.obs_id, set()).add("overlaps_device_id")
                flags.setdefault(perception.device_id.obs_id, set()).add("overlaps_device_id")
    return {key: sorted(value) for key, value in flags.items()}


def assess_observation(obs, audit_state: ObservationAudit, width: int, height: int,
                       config: ComparisonConfig, *, text_attr: str = "text") -> ObsReliability:
    codes = set(getattr(obs, "issues", []) or []) | set(getattr(obs, "extraction_flags", []) or [])
    verification = getattr(getattr(obs, "provenance", None), "verification", None)
    if verification is not None and verification.outcome == "conflict":
        codes.add("verification_conflict")
    reasons: list[str] = []
    problem = box_problem(obs.box_px, width, height) if obs.box_valid else (box_problem(obs.box_px, width, height) or "box_marked_invalid")
    if codes & LOCALIZATION_CODES and problem is None:
        problem = sorted(codes & LOCALIZATION_CODES)[0]
    occluded = obs.status == "occluded" or "observation_occluded" in codes
    duplicate = bool(codes & DUPLICATE_CODES)
    structural = sorted(codes & STRUCTURAL_CODES)
    known = OCR_CODES | LOCALIZATION_CODES | DUPLICATE_CODES | STRUCTURAL_CODES | INFO_CODES | {"observation_occluded"}
    unknown = {c for c in codes - known if not perception_diagnostic(c)}
    if unknown or (getattr(obs, "needs_review", False) and not codes):
        structural.append("unclassified_review_flag")
    unaudited = any(p.startswith("unaudited_") or p.startswith("invalid_") or p == "field_not_permitted"
                    for p in audit_state.problems)

    presence = "reliable" if problem is None else "uncertain"
    if duplicate:
        presence = "uncertain"; reasons.append("possible duplicate detection")
    localization = "reliable" if problem is None and not structural and not duplicate and not occluded else (
        "unavailable" if problem else "uncertain")
    if problem:
        reasons.append(f"invalid bounding box ({problem})")
    if structural:
        reasons.append("structural flags: " + ", ".join(structural))
    if occluded:
        reasons.append("observation is occluded")

    text = getattr(obs, text_attr)
    ocr_reason = None
    if unaudited:
        ocr, ocr_reason = "uncertain", "reviewed value is not explained by a valid correction audit"
    elif occluded:
        ocr, ocr_reason = "uncertain", "occluded label"
    elif (audit_state.text_corrected or (audit_state.status_corrected and obs.status == "ok")) and (
            text and text.strip() and config.human_correction_resolves_ocr):
        ocr, ocr_reason = "reliable", "resolved by audited human correction"
    elif text is None or not text.strip():
        ocr, ocr_reason = "unavailable", "label unreadable"
    elif obs.status in ("unreadable", "ambiguous") or codes & OCR_CODES:
        ocr = "uncertain"
        ocr_reason = "label ambiguous" if obs.status == "ambiguous" or "verification_conflict" in codes else (
            "label unreadable" if obs.status == "unreadable" else "OCR flags: " + ", ".join(sorted(codes & OCR_CODES)))
    else:
        ocr = "reliable"
    if ocr_reason:
        reasons.append(ocr_reason)
    return ObsReliability(presence, localization, ocr, occluded, duplicate, structural, problem, ocr_reason,
                          audit_state.text_corrected, unaudited, reasons)
