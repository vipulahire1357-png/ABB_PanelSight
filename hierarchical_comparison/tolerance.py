"""Module C - adaptive, bounded position tolerances.

For an approved position group g with reference ferrule width w_g and height h_g (device
units) and nearest neighbouring group distance d_g:

    tol_u(g) = min( clamp(k_u * w_g + camera_u, min_u, max_u),  safety * d_g )
    tol_v(g) = clamp(k_v * h_g + camera_v, min_v, max_v)
    tol_gap(g) = spacing_rel * gap_g + spacing_abs

The separation bound guarantees tol_u(a) + tol_u(b) < d(a, b) for neighbours, so two
neighbouring approved positions can never both accept the same observation.

Calibration: when at least calibration_min_captures verified captures of the same
approved reference are available, per-position deviations are summarized robustly,

    sigma = 1.4826 * MAD(|d|),   tol = median(|d|) + z * sigma,

then clamped to [min, max] and to the separation bound. Deviations from unverified or
potentially defective inspections must never be supplied.
"""
from __future__ import annotations

import hashlib
import json
import statistics
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field

from .wiring_config import ToleranceConfig


@dataclass(frozen=True)
class GroupTolerance:
    tol_u: float
    tol_v: float
    tol_gap_prev: float | None
    tol_gap_next: float | None
    separation_bound_u: float | None
    source: str


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def group_tolerances(centres: Sequence[float], widths: Sequence[float], heights: Sequence[float],
                     cfg: ToleranceConfig, calibrated: Mapping[int, tuple[float, float]] | None = None
                     ) -> list[GroupTolerance]:
    """centres/widths/heights are per position group, ordered left to right."""
    out = []
    n = len(centres)
    for i in range(n):
        dists = []
        if i > 0:
            dists.append(centres[i] - centres[i - 1])
        if i + 1 < n:
            dists.append(centres[i + 1] - centres[i])
        nearest = min(dists) if dists else None
        tu = _clamp(cfg.k_u * widths[i] + cfg.camera_u, cfg.min_u, cfg.max_u)
        tv = _clamp(cfg.k_v * heights[i] + cfg.camera_v, cfg.min_v, cfg.max_v)
        source = "default"
        if calibrated and i in calibrated:
            cu, cv = calibrated[i]
            tu, tv = _clamp(cu, cfg.min_u, cfg.max_u), _clamp(cv, cfg.min_v, cfg.max_v)
            source = "calibrated"
        bound = cfg.separation_safety * nearest if nearest is not None else None
        if bound is not None:
            tu = min(tu, bound)
        gp = cfg.spacing_rel * (centres[i] - centres[i - 1]) + cfg.spacing_abs if i > 0 else None
        gn = cfg.spacing_rel * (centres[i + 1] - centres[i]) + cfg.spacing_abs if i + 1 < n else None
        out.append(GroupTolerance(round(tu, 6), round(tv, 6), None if gp is None else round(gp, 6),
                                  None if gn is None else round(gn, 6), None if bound is None else round(bound, 6), source))
    return out


class ToleranceCalibration(BaseModel):
    """Robust per-position tolerance estimates from verified captures of one approved reference."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)
    schema_version: str = "panelsight.wiring_tolerance_calibration.v1"
    signature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    captures: int = Field(ge=1)
    positions: dict[str, tuple[float, float]] = Field(description="position_id -> (tol_u, tol_v)")
    statistics: dict[str, dict[str, float]] = Field(default_factory=dict)
    calibration_sha256: str = ""

    def content_sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(mode="json", exclude={"calibration_sha256"}),
                                         sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def calibrate(signature_sha256: str, deviations: Mapping[str, Iterable[tuple[float, float]]], captures: int,
              cfg: ToleranceConfig) -> ToleranceCalibration:
    """deviations: position_id -> iterable of (du, dv) measured on independently verified captures."""
    if captures < cfg.calibration_min_captures:
        raise ValueError(f"At least {cfg.calibration_min_captures} verified captures are required for calibration")
    positions, stats = {}, {}
    for pid in sorted(deviations):
        values = list(deviations[pid])
        if len(values) < cfg.calibration_min_captures:
            continue
        result = []
        for axis in (0, 1):
            d = [abs(v[axis]) for v in values]
            med = statistics.median(d)
            mad = statistics.median([abs(x - med) for x in d])
            result.append(med + cfg.calibration_z * 1.4826 * mad)
            stats.setdefault(pid, {}).update({f"median_{'uv'[axis]}": round(med, 6), f"mad_{'uv'[axis]}": round(mad, 6)})
        positions[pid] = (round(result[0], 6), round(result[1], 6))
    model = ToleranceCalibration(signature_sha256=signature_sha256, captures=captures, positions=positions,
                                 statistics=stats)
    return model.model_copy(update={"calibration_sha256": model.content_sha256()})
