"""Typed, versioned, validated comparison configuration.

All geometric thresholds are dimensionless: horizontal distances are expressed as a fraction
of the reference row pitch, vertical distances as a fraction of the reference ferrule height,
sizes as log ratios, registration errors as a fraction of the device diagonal. Nothing depends
on absolute image resolution.

Every default is PROVISIONAL. They were chosen from geometric reasoning about evenly pitched
terminal rows and validated only on synthetic data (see reports/benchmark_results.json).
They are not calibrated on ABB production images.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CONFIG_VERSION = "panelsight.comparison.config.v1"

DEFAULT_CONFUSABLE_PAIRS: tuple[tuple[str, str], ...] = (
    ("O", "0"), ("D", "0"), ("Q", "0"), ("I", "1"), ("L", "1"), ("l", "1"), ("|", "1"),
    ("S", "5"), ("B", "8"), ("Z", "2"), ("G", "6"), ("T", "7"),
)


class ComparisonConfig(BaseModel):
    """Comparison thresholds and policies. Immutable; identified by `digest()`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    config_version: str = CONFIG_VERSION

    # ---- Correspondence (device-relative, dimensionless) -------------------------------
    # A match is admissible only if |du| <= gate_pitch_fraction * pitch. 0.45 keeps the gate
    # strictly below half a pitch, so one observation can never be admissible for two evenly
    # pitched neighbouring positions at the same time.
    gate_pitch_fraction: float = Field(0.45, gt=0.05, lt=0.5)
    # |dv| <= gate_height_fraction * reference ferrule height. Rows are matched separately, so
    # this only rejects implausible vertical displacement inside a row.
    gate_height_fraction: float = Field(0.75, gt=0.05, le=3.0)
    # Unmatched observations closer than near_miss_pitch_fraction * pitch to an expected
    # position are treated as ambiguous rather than as confirmed extra / missing ferrules.
    near_miss_pitch_fraction: float = Field(0.8, gt=0.45, le=2.0)
    # Cost of leaving one expected or observed element unmatched in the monotonic alignment.
    # Admissible match costs are <= 2 + size_weight, so gap_penalty=2.0 makes every admissible
    # match preferable to two gaps.
    gap_penalty: float = Field(2.0, gt=0.0, le=100.0)
    size_weight: float = Field(0.25, ge=0.0, le=2.0)
    # Size disagreement above this log ratio (ln 2 = 0.69 -> factor 2) marks the match uncertain.
    max_size_log_ratio: float = Field(0.69, gt=0.05, le=3.0)
    # A competing admissible candidate whose cost is within this margin makes a match ambiguous.
    ambiguity_margin: float = Field(0.35, ge=0.0, le=5.0)
    # Pitch fallback for single-ferrule rows: pitch = single_ferrule_pitch_factor * width.
    single_ferrule_pitch_factor: float = Field(1.5, ge=1.0, le=5.0)
    # Lower bound of pitch as a fraction of median ferrule width (protects against near-duplicates).
    min_pitch_width_fraction: float = Field(0.5, gt=0.0, le=2.0)
    duplicate_iou: float = Field(0.5, gt=0.0, le=1.0)

    # ---- Level 1: device-relative normalization ------------------------------------------
    # |ln(aspect_ref / aspect_insp)| above this suggests perspective/rotation/bad detection.
    device_aspect_log_tolerance: float = Field(0.15, gt=0.0, le=2.0)
    # Systematic median |du| of matches above this fraction of pitch means the device frame is
    # inconsistent (for example a mis-detected device box).
    max_systematic_shift_pitch_fraction: float = Field(0.25, gt=0.0, le=1.0)
    # Fitted horizontal scale of matched centres must stay within 1 +/- this tolerance.
    max_systematic_scale_deviation: float = Field(0.12, gt=0.0, le=1.0)

    # ---- Level 2: image registration ------------------------------------------------------
    registration_enabled: bool = True
    registration_max_side: int = Field(1024, ge=128, le=4096)
    orb_features: int = Field(2000, ge=100, le=10000)
    ratio_test: float = Field(0.75, gt=0.3, lt=1.0)
    min_matches: int = Field(30, ge=4, le=5000)
    min_inliers: int = Field(25, ge=4, le=5000)
    min_inlier_ratio: float = Field(0.30, gt=0.0, le=1.0)
    ransac_threshold_rel: float = Field(0.012, gt=0.0, le=0.2)
    max_reprojection_rel: float = Field(0.010, gt=0.0, le=0.2)
    min_inlier_coverage: float = Field(0.20, ge=0.0, le=1.0)
    min_scale: float = Field(0.2, gt=0.0, le=1.0)
    max_scale: float = Field(5.0, ge=1.0, le=50.0)
    max_rotation_deg: float = Field(20.0, ge=0.0, le=90.0)
    max_anisotropy: float = Field(1.6, ge=1.0, le=10.0)
    allow_homography: bool = True
    max_perspective_distortion: float = Field(0.35, ge=0.0, le=2.0)
    homography_min_inlier_gain: float = Field(1.15, ge=1.0, le=5.0)
    max_projected_outside_fraction: float = Field(0.15, ge=0.0, le=1.0)

    # ---- Missing / extra evidence policy --------------------------------------------------
    min_inside_fraction_for_absence: float = Field(0.9, gt=0.0, le=1.0)
    extra_device_margin: float = Field(0.35, ge=0.0, le=5.0)
    require_row_anchor_for_missing: bool = True
    image_quality_warnings_block_pass: bool = True

    # ---- Labels ---------------------------------------------------------------------------
    device_aliases: dict[str, list[str]] = Field(default_factory=dict)
    device_name_case_insensitive: bool = True
    device_id_case_sensitive: bool = True
    ferrule_label_case_sensitive: bool = True
    ocr_confusable_pairs: tuple[tuple[str, str], ...] = DEFAULT_CONFUSABLE_PAIRS

    # ---- Correction policy ----------------------------------------------------------------
    human_correction_resolves_ocr: bool = True

    @field_validator("device_aliases")
    @classmethod
    def _aliases(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        seen: dict[str, str] = {}
        for canonical, aliases in value.items():
            if not canonical.strip():
                raise ValueError("Device alias keys must be non-empty.")
            for alias in [canonical, *aliases]:
                key = " ".join(alias.split()).casefold()
                if not key:
                    raise ValueError("Device aliases must be non-empty.")
                if key in seen and seen[key] != canonical:
                    raise ValueError(f"Alias {alias!r} maps to more than one canonical device type.")
                seen[key] = canonical
        return value

    @field_validator("ocr_confusable_pairs")
    @classmethod
    def _pairs(cls, value):
        for pair in value:
            if len(pair) != 2 or any(len(ch) != 1 for ch in pair):
                raise ValueError("OCR confusable pairs must be pairs of single characters.")
        return tuple(tuple(p) for p in value)

    @model_validator(mode="after")
    def _ranges(self):
        if self.min_scale >= self.max_scale:
            raise ValueError("min_scale must be smaller than max_scale.")
        if self.min_inliers > self.min_matches:
            raise ValueError("min_inliers cannot exceed min_matches.")
        if self.near_miss_pitch_fraction <= self.gate_pitch_fraction:
            raise ValueError("near_miss_pitch_fraction must exceed gate_pitch_fraction.")
        return self

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


def load_config(path: str | Path | None) -> ComparisonConfig:
    """Load a JSON configuration file (unknown keys are rejected)."""
    if path is None:
        return ComparisonConfig()
    raw = Path(path).read_bytes()
    if len(raw) > 1_000_000:
        raise ValueError("Configuration file is too large.")
    return ComparisonConfig.model_validate(json.loads(raw.decode("utf-8"), parse_constant=_reject_constant))


def _reject_constant(value: str):
    raise ValueError(f"Non-finite JSON constant {value!r} is not allowed.")
