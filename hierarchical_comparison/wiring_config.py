"""Versioned Phase 5 wiring-comparison thresholds: panelsight.wiring_comparison.config.1.

Kept separate from the Phase 4 configuration so that historical (v1) comparisons keep
their configuration digest and behaviour. Units:

- u: device-relative horizontal coordinate, fraction of device width W.
- v: device-relative vertical coordinate, fraction of device height H.
- "ferrule width" is the reference ferrule box width in u units.

All values are engineering defaults. They are bounded so that neighbouring approved
positions always remain distinguishable, and they must be validated on representative,
independently reviewed captures (PILOT_VALIDATION_PROTOCOL.md) before production use.
They must never be widened to improve PASS rates.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .exceptions import ConfigurationError

WIRING_CONFIG_VERSION = "panelsight.wiring_comparison.config.1"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True, strict=True)


class ToleranceConfig(_Strict):
    # Horizontal: tol_u = clamp(k_u * ferrule_width + camera_u, min_u, max_u), then <= separation bound.
    k_u: float = Field(0.5, ge=0, le=3, description="Fraction of reference ferrule width")
    camera_u: float = Field(0.015, ge=0, le=0.2, description="Crop/camera allowance, device widths")
    min_u: float = Field(0.02, gt=0, le=0.5)
    max_u: float = Field(0.15, gt=0, le=0.5)
    separation_safety: float = Field(0.4, gt=0, lt=0.5,
                                     description="tol_u <= safety x nearest neighbouring position distance")
    # Vertical: sleeve displacement along the cable is larger than lateral displacement.
    k_v: float = Field(0.6, ge=0, le=5, description="Fraction of reference ferrule height")
    camera_v: float = Field(0.03, ge=0, le=0.5, description="Crop/camera allowance, device heights")
    min_v: float = Field(0.04, gt=0, le=1)
    max_v: float = Field(0.25, gt=0, le=1)
    # Neighbouring spacing: |gap_obs - gap_exp| <= spacing_rel * gap_exp + spacing_abs.
    spacing_rel: float = Field(0.35, ge=0, le=2)
    spacing_abs: float = Field(0.02, ge=0, le=0.5)
    # Device boundary expansion of the row regions (u units, both sides).
    boundary_expansion_u: float = Field(0.06, ge=0, le=0.5)
    # Region band padding beyond the learned vertical band (in addition to tol_v).
    band_padding_v: float = Field(0.02, ge=0, le=0.5)
    # Ferrules whose centres differ by less than this fraction of their mean width share
    # one indistinguishable physical position (multi-capacity terminal).
    stack_merge_fraction: float = Field(0.5, gt=0, le=1)
    # Systematic per-row offset (device box bias) that may be removed before comparison.
    max_row_offset_u: float = Field(0.03, ge=0, le=0.2)
    # Alignment gate: a pair is admissible when du <= gate_factor * tol_u.
    gate_factor: float = Field(2.5, ge=1, le=10)
    # A same-identity ferrule displaced by at least this fraction of the nearest approved pitch
    # (beyond the midpoint) is at a different physical position than approved.
    relocation_fraction: float = Field(0.6, gt=0.5, le=1.5)
    orientation_deg: float = Field(2.0, ge=0, le=45)
    # Calibration (robust statistics over verified reference captures).
    calibration_min_captures: int = Field(5, ge=3, le=1000)
    calibration_z: float = Field(3.0, gt=0, le=10)

    @model_validator(mode="after")
    def _bounds(self):
        if self.min_u > self.max_u or self.min_v > self.max_v:
            raise ValueError("Tolerance minimum exceeds maximum")
        return self


class QualityPolicy(_Strict):
    """Global image-quality metrics only escalate when severe. Mild warnings are diagnostics.
    Local impact is captured by the required observations themselves (unreadable or
    occluded IDs always prevent PASS)."""
    severe_blur_score_below: float = Field(20.0, ge=0, description="Laplacian variance; QUALITY_BLUR_THRESHOLD is 60")
    severe_dark_fraction_above: float = Field(0.6, ge=0, le=1)
    severe_clipped_fraction_above: float = Field(0.5, ge=0, le=1)


class AbsencePolicy(_Strict):
    min_region_coverage: float = Field(0.6, gt=0, le=1,
                                       description="Verified/attested region must cover this fraction of the projection")
    blocking_overlap: float = Field(0.25, ge=0, le=1,
                                    description="Unresolved observation covering this fraction blocks absence")


class WiringConfig(_Strict):
    config_version: str = WIRING_CONFIG_VERSION
    tolerance: ToleranceConfig = Field(default_factory=ToleranceConfig)
    quality: QualityPolicy = Field(default_factory=QualityPolicy)
    absence: AbsencePolicy = Field(default_factory=AbsencePolicy)
    unassigned_outside_regions: Literal["diagnostic", "review"] = "diagnostic"

    @model_validator(mode="after")
    def _version(self):
        if self.config_version != WIRING_CONFIG_VERSION:
            raise ValueError(f"Unsupported wiring config version {self.config_version!r}")
        return self

    def sha256(self) -> str:
        data = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()


def load_wiring_config(source: str | Path | dict[str, Any] | WiringConfig | None = None) -> WiringConfig:
    try:
        if source is None:
            return WiringConfig()
        if isinstance(source, WiringConfig):
            return WiringConfig.model_validate(source.model_dump(mode="json"))
        if isinstance(source, dict):
            return WiringConfig.model_validate(source)
        raw = Path(source).read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError("Configuration file is too large")
        return WiringConfig.model_validate(json.loads(raw.decode("utf-8")))
    except (ValidationError, OSError, ValueError, TypeError) as exc:
        raise ConfigurationError("Invalid wiring comparison configuration") from exc
