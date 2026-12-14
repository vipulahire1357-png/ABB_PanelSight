"""Heuristic image quality checks (blur, glare, exposure, resolution)."""
from __future__ import annotations

import cv2
import numpy as np

from ..domain.models import QualityReport

BLUR_MIN = 60.0          # variance of Laplacian
GLARE_MAX = 0.08         # fraction of near-saturated pixels (excluding expected white labels is not possible)
DARK_MEAN_MIN = 45.0
BRIGHT_MEAN_MAX = 225.0


def assess_quality(rgb: np.ndarray, min_side: int = 400) -> QualityReport:
    if rgb.size == 0:
        raise ValueError("empty image")
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sat = float(np.count_nonzero(gray >= 252)) / gray.size
    mean = float(gray.mean())
    warnings: list[str] = []
    if min(h, w) < min_side:
        warnings.append(f"LOW_RESOLUTION: shortest side {min(h, w)} px < {min_side} px")
    if blur < BLUR_MIN:
        warnings.append(f"BLUR: sharpness {blur:.1f} < {BLUR_MIN}")
    if sat > GLARE_MAX:
        warnings.append(f"GLARE: {sat:.1%} saturated pixels")
    if mean < DARK_MEAN_MIN:
        warnings.append(f"UNDEREXPOSED: mean brightness {mean:.0f}")
    if mean > BRIGHT_MEAN_MAX:
        warnings.append(f"OVEREXPOSED: mean brightness {mean:.0f}")
    return QualityReport(width_px=w, height_px=h, blur_score=round(blur, 2), glare_ratio=round(sat, 5),
                         mean_brightness=round(mean, 2), warnings=warnings)
