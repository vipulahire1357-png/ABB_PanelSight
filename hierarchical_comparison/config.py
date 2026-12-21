"""Validated, versioned Phase 4 thresholds.

Geometric quantities are normalized by device dimensions (device widths) or by the
global similarity scale; no fixed pixel thresholds are used. Values are engineering
defaults, not calibrated probabilities, and must be validated on representative,
independently verified crops before production use.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .exceptions import ConfigurationError

CONFIG_VERSION = "panelsight.hierarchical_comparison.config.1"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True, strict=True)


class AlignmentConfig(_Strict):
    """Global similarity estimation from device boxes (no OCR)."""
    inlier_tolerance: float = Field(0.35, gt=0, le=2, description="Centre residual, projected device widths")
    max_size_log_ratio: float = Field(0.35, gt=0, le=3, description="|log| size ratio gate after scaling")
    max_rms_residual: float = Field(0.2, gt=0, le=2)
    min_inlier_fraction: float = Field(0.5, gt=0, le=1)
    max_rotation_deg: float = Field(15.0, ge=0, le=45)
    min_scale: float = Field(0.2, gt=0, le=1)
    max_scale: float = Field(5.0, ge=1, le=50)
    tie_residual_margin: float = Field(0.05, ge=0, le=1)
    ocr_tiebreak_min_votes: int = Field(2, ge=1, le=64)


class CorrespondenceConfig(_Strict):
    position_gate: float = Field(0.5, gt=0, le=5, description="Max centre residual, projected device widths")
    size_gate: float = Field(0.5, gt=0, le=5, description="Max summed |log| width/height ratio")
    accept_cost: float = Field(0.6, gt=0, le=10)
    min_margin: float = Field(0.15, gt=0, le=10)
    unmatched_cost: float = Field(1.0, gt=0, le=100)
    weight_position: float = Field(1.0, ge=0, le=10)
    weight_size: float = Field(0.5, ge=0, le=10)
    weight_neighbours: float = Field(0.2, ge=0, le=10)
    weight_type_mismatch: float = Field(0.5, ge=0, le=10)
    region_overlap_conflict: float = Field(0.1, ge=0, le=1,
                                           description="Fraction of a projected region covered by another object")


class FerruleConfig(_Strict):
    provisional_slot_policy: Literal["compare"] = "compare"

    @field_validator("provisional_slot_policy", mode="before")
    @classmethod
    def _legacy_policy(cls, value):
        return "compare" if value == "review" else value
    v_band_padding: float = Field(0.05, ge=0, le=1, description="Projected ferrule band padding, device heights")
    default_upper_band_v: list[float] = Field(default_factory=lambda: [-0.35, -0.02], min_length=2, max_length=2,
                                              description="Fallback projected ferrule band (v) for upper rows")
    default_lower_band_v: list[float] = Field(default_factory=lambda: [1.02, 1.35], min_length=2, max_length=2)
    orientation_tolerance_deg: float = Field(2.0, ge=0, le=45,
                                             description="Max disagreement between global and device frame rotation")
    duplicate_iou: float = Field(0.5, gt=0, le=1, description="IoU above which two ferrules may be one detection")


class EvidenceConfig(_Strict):
    attestation_min_coverage: float = Field(0.6, gt=0, le=1,
                                            description="Fraction of the projected region covered by an attestation")
    require_verified_reference_for_extra_device: bool = True


class HierarchicalComparisonConfig(_Strict):
    config_version: str = CONFIG_VERSION
    alignment: AlignmentConfig = Field(default_factory=AlignmentConfig)
    correspondence: CorrespondenceConfig = Field(default_factory=CorrespondenceConfig)
    ferrules: FerruleConfig = Field(default_factory=FerruleConfig)
    evidence: EvidenceConfig = Field(default_factory=EvidenceConfig)

    @model_validator(mode="after")
    def _check(self):
        if self.config_version != CONFIG_VERSION:
            raise ValueError(f"Unsupported hierarchical comparison config version {self.config_version!r}")
        for band in (self.ferrules.default_upper_band_v, self.ferrules.default_lower_band_v):
            if not band[0] < band[1]:
                raise ValueError("Fallback ferrule bands must be increasing")
        if self.correspondence.accept_cost > self.correspondence.unmatched_cost:
            raise ValueError("accept_cost must not exceed unmatched_cost")
        return self

    def sha256(self) -> str:
        data = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()


def load_config(source: str | Path | dict[str, Any] | HierarchicalComparisonConfig | None = None
                ) -> HierarchicalComparisonConfig:
    try:
        if source is None:
            return HierarchicalComparisonConfig()
        if isinstance(source, HierarchicalComparisonConfig):
            return HierarchicalComparisonConfig.model_validate(source.model_dump(mode="json"))
        if isinstance(source, dict):
            return HierarchicalComparisonConfig.model_validate(source)
        raw = Path(source).read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError("Configuration file is too large")
        data = json.loads(raw.decode("utf-8"))
        return HierarchicalComparisonConfig.model_validate(data)
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        raise ConfigurationError("Invalid hierarchical comparison configuration") from exc
