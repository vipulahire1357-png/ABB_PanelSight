"""Adaptive spatial alignment.

Level 1  device-relative normalization (default): both device boxes valid and geometrically
         consistent. O(1), no image processing.
Level 2  image registration (only when Level 1 is unavailable or inconsistent): ORB features
         restricted to the stable device body of the reference (ferrules, wiring and the
         editable device-ID label are masked out), ratio test, deterministic seeded RANSAC
         similarity estimate, optional homography, then strict geometric validation.
Level 3  no reliable alignment: correspondence results are downgraded to REVIEW.

Reflections are always rejected (det < 0), so a mirrored image can never hide a swap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from .config import ComparisonConfig
from .geometry import Frame, project_box


@dataclass
class Alignment:
    method: str               # device_relative | similarity | homography | none
    level: int
    accepted: bool
    reliable: bool
    ref_frame: Frame | None = None      # frame used to normalize reference boxes
    insp_frame: Frame | None = None     # frame used to normalize inspection boxes
    H: np.ndarray | None = None         # 3x3 reference px -> inspection px (Level 2)
    quality: dict[str, Any] = field(default_factory=dict)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def ref_box_to_inspection(self, box) -> list[float] | None:
        """Map a reference pixel box into inspection pixels, if alignment is accepted."""
        if not self.accepted:
            return None
        if self.H is not None:
            return project_box(self.H, box)
        u, v, wn, hn = self.ref_frame.to_rel(box)
        return self.insp_frame.from_rel(u, v, wn, hn)

    def ref_rel(self, box):
        """Reference box in the common normalized frame."""
        if self.H is not None:
            return self.insp_frame.to_rel(project_box(self.H, box))
        return self.ref_frame.to_rel(box)

    def insp_rel(self, box):
        return self.insp_frame.to_rel(box)


def level1(ref_device_box, insp_device_box, ref_device_ok: bool, insp_device_ok: bool,
           config: ComparisonConfig) -> Alignment:
    attempt: dict[str, Any] = {"method": "device_relative"}
    if not (ref_device_ok and insp_device_ok):
        attempt.update(accepted=False, reason="device box missing or unreliable in reference or inspection")
        return Alignment("none", 3, False, False, attempts=[attempt], reasons=[attempt["reason"]])
    rf, inf = Frame.from_box(ref_device_box), Frame.from_box(insp_device_box)
    aspect_log = abs(math.log(rf.aspect / inf.aspect))
    attempt.update(aspect_log_ratio=round(aspect_log, 4), scale_x=round(inf.w / rf.w, 4), scale_y=round(inf.h / rf.h, 4))
    if aspect_log > config.device_aspect_log_tolerance:
        attempt.update(accepted=False, reason="device aspect ratio differs beyond tolerance (perspective, rotation or detection error)")
        return Alignment("none", 3, False, False, attempts=[attempt], reasons=[attempt["reason"]])
    attempt.update(accepted=True, reason="device boxes valid and geometrically consistent")
    return Alignment("device_relative", 1, True, True, rf, inf, None,
                     quality={"aspect_log_ratio": round(aspect_log, 4)}, attempts=[attempt])


def _gray_scaled(rgb: np.ndarray, max_side: int) -> tuple[np.ndarray, float]:
    h, w = rgb.shape[:2]
    scale = min(1.0, max_side / float(max(h, w)))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if scale < 1.0:
        gray = cv2.resize(gray, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    return gray, scale


def _polygon_area(pts: np.ndarray) -> float:
    if len(pts) < 3:
        return 0.0
    hull = cv2.convexHull(pts.astype(np.float32))
    return float(cv2.contourArea(hull))


def register(ref_rgb: np.ndarray, insp_rgb: np.ndarray, ref_device_box, ref_exclude_boxes: list,
             insp_search_box, config: ComparisonConfig) -> Alignment:
    """Estimate and validate a reference->inspection transform from the device body."""
    attempts: list[dict[str, Any]] = []
    base = {"method": "registration"}
    if ref_device_box is None:
        base.update(accepted=False, reason="reference device box unavailable; no stable registration region")
        return Alignment("none", 3, False, False, attempts=[base], reasons=[base["reason"]])
    ref_gray, rs = _gray_scaled(ref_rgb, config.registration_max_side)
    insp_gray, is_ = _gray_scaled(insp_rgb, config.registration_max_side)
    mask_ref = np.zeros_like(ref_gray)
    x0, y0, x1, y1 = [int(round(v * rs)) for v in ref_device_box]
    mask_ref[max(0, y0):y1, max(0, x0):x1] = 255
    for box in ref_exclude_boxes:
        bx0, by0, bx1, by1 = [int(round(v * rs)) for v in box]
        pad = 2
        mask_ref[max(0, by0 - pad):by1 + pad, max(0, bx0 - pad):bx1 + pad] = 0
    mask_insp = None
    if insp_search_box is not None:
        mask_insp = np.zeros_like(insp_gray)
        sx0, sy0, sx1, sy1 = insp_search_box
        mw, mh = (sx1 - sx0) * 0.25, (sy1 - sy0) * 0.25
        sx0, sy0, sx1, sy1 = [int(round(v * is_)) for v in (sx0 - mw, sy0 - mh, sx1 + mw, sy1 + mh)]
        mask_insp[max(0, sy0):max(0, sy1), max(0, sx0):max(0, sx1)] = 255
    orb = cv2.ORB_create(nfeatures=config.orb_features, scaleFactor=1.2, nlevels=8, edgeThreshold=15,
                         patchSize=31, fastThreshold=10)
    kr, dr = orb.detectAndCompute(ref_gray, mask_ref)
    ki, di = orb.detectAndCompute(insp_gray, mask_insp)
    diag = {"reference_keypoints": len(kr), "inspection_keypoints": len(ki),
            "registration_scale_reference": round(rs, 6), "registration_scale_inspection": round(is_, 6)}
    if dr is None or di is None or len(kr) < config.min_matches or len(ki) < config.min_matches:
        base.update(diag, accepted=False, reason="insufficient stable features")
        return Alignment("none", 3, False, False, attempts=[base], reasons=[base["reason"]])
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    knn = matcher.knnMatch(dr, di, k=2)
    good = [m[0] for m in knn if len(m) == 2 and m[0].distance < config.ratio_test * m[1].distance]
    # deterministic ordering and one-to-one on the inspection side
    good.sort(key=lambda m: (m.distance, m.queryIdx, m.trainIdx))
    used, unique = set(), []
    for m in good:
        if m.trainIdx not in used:
            used.add(m.trainIdx); unique.append(m)
    diag["ratio_test_matches"] = len(unique)
    if len(unique) < config.min_matches:
        base.update(diag, accepted=False, reason="insufficient feature matches")
        return Alignment("none", 3, False, False, attempts=[base], reasons=[base["reason"]])
    src = np.float32([kr[m.queryIdx].pt for m in unique]) / rs   # reference full-resolution px
    dst = np.float32([ki[m.trainIdx].pt for m in unique]) / is_  # inspection full-resolution px
    dev_w, dev_h = ref_device_box[2] - ref_device_box[0], ref_device_box[3] - ref_device_box[1]
    ref_diag = math.hypot(dev_w, dev_h)
    thr = max(1.0, config.ransac_threshold_rel * ref_diag)

    candidates = []
    cv2.setRNGSeed(12345)
    A, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=thr,
                                         maxIters=5000, confidence=0.999, refineIters=10)
    if A is not None and inl is not None:
        candidates.append(("similarity", np.vstack([A, [0.0, 0.0, 1.0]]), inl.ravel().astype(bool)))
    if config.allow_homography:
        cv2.setRNGSeed(12345)
        Hh, inlh = cv2.findHomography(src, dst, cv2.RANSAC, thr, maxIters=5000, confidence=0.999)
        if Hh is not None and inlh is not None and abs(Hh[2, 2]) > 1e-12:
            candidates.append(("homography", Hh / Hh[2, 2], inlh.ravel().astype(bool)))

    evaluated = []
    for name, H, inliers in candidates:
        ok, quality, reasons = _validate(name, H, src, dst, inliers, ref_device_box, insp_rgb.shape, ref_diag, config)
        attempt = {"method": name, **diag, **quality, "accepted": ok, "reason": "; ".join(reasons) or "validated"}
        attempts.append(attempt)
        evaluated.append((name, H, ok, quality))
    accepted = [e for e in evaluated if e[2]]
    if not accepted:
        reasons = [a["reason"] for a in attempts] or ["transform estimation failed"]
        if not attempts:
            attempts.append({**base, **diag, "accepted": False, "reason": "transform estimation failed"})
        return Alignment("none", 3, False, False, attempts=attempts, reasons=reasons)
    chosen = next((e for e in accepted if e[0] == "similarity"), accepted[0])
    homog = next((e for e in accepted if e[0] == "homography"), None)
    if homog is not None and chosen[0] == "similarity":
        if homog[3]["inliers"] >= config.homography_min_inlier_gain * chosen[3]["inliers"]:
            chosen = homog
    name, H, _, quality = chosen
    insp_device = project_box(H, ref_device_box)
    frame = Frame.from_box(insp_device)
    return Alignment(name, 2, True, True, frame, frame, H, quality=quality, attempts=attempts)


def _jacobian(H: np.ndarray, x: float, y: float) -> np.ndarray:
    """Local 2x2 Jacobian of the projective map at (x, y) (equals H[:2,:2] for affine maps)."""
    w = H[2, 0] * x + H[2, 1] * y + H[2, 2]
    if abs(w) < 1e-12:
        return np.zeros((2, 2))
    px = (H[0, 0] * x + H[0, 1] * y + H[0, 2]) / w
    py = (H[1, 0] * x + H[1, 1] * y + H[1, 2]) / w
    return (H[:2, :2] - np.outer([px, py], H[2, :2])) / w


def _validate(name, H, src, dst, inliers, ref_device_box, insp_shape, ref_diag, config):
    reasons: list[str] = []
    n_in = int(inliers.sum())
    ratio = n_in / max(1, len(inliers))
    quality: dict[str, Any] = {"inliers": n_in, "matches": int(len(inliers)), "inlier_ratio": round(ratio, 4)}
    if n_in < config.min_inliers:
        reasons.append("too few inliers")
    if ratio < config.min_inlier_ratio:
        reasons.append("inlier ratio too low")
    if not np.all(np.isfinite(H)):
        reasons.append("non-finite transform")
        return False, quality, reasons
    cx, cy = (ref_device_box[0] + ref_device_box[2]) / 2.0, (ref_device_box[1] + ref_device_box[3]) / 2.0
    M = _jacobian(H, cx, cy)
    det = float(np.linalg.det(M))
    quality["determinant"] = round(det, 6)
    corner_dets = [float(np.linalg.det(_jacobian(H, x, y))) for x in (ref_device_box[0], ref_device_box[2])
                   for y in (ref_device_box[1], ref_device_box[3])]
    if det <= 0 or min(corner_dets) <= 0:
        reasons.append("degenerate or reflecting transform")
        return False, quality, reasons
    sv = np.linalg.svd(M, compute_uv=False)
    scale = math.sqrt(det)
    anis = float(sv[0] / max(sv[1], 1e-12))
    rot = math.degrees(math.atan2(M[1, 0] - M[0, 1], M[0, 0] + M[1, 1]))
    quality.update(scale=round(scale, 4), anisotropy=round(anis, 4), rotation_deg=round(rot, 3),
                   condition_number=round(anis, 4))
    if not (config.min_scale <= scale <= config.max_scale):
        reasons.append("implausible scale")
    if anis > config.max_anisotropy:
        reasons.append("transform is badly conditioned (anisotropic)")
    if abs(rot) > config.max_rotation_deg:
        reasons.append("implausible rotation")
    pts = np.hstack([src, np.ones((len(src), 1), np.float32)]) @ H.T
    with np.errstate(divide="ignore", invalid="ignore"):
        proj = pts[:, :2] / pts[:, 2:3]
    err = np.linalg.norm(proj - dst, axis=1)
    rms = float(np.sqrt(np.mean(err[inliers] ** 2))) if n_in else float("inf")
    quality["reprojection_rms_px"] = round(rms, 4)
    quality["reprojection_rms_rel"] = round(rms / ref_diag, 6) if ref_diag else None
    if not math.isfinite(rms) or rms > config.max_reprojection_rel * ref_diag:
        reasons.append("reprojection error too high")
    dev_area = (ref_device_box[2] - ref_device_box[0]) * (ref_device_box[3] - ref_device_box[1])
    coverage = _polygon_area(src[inliers]) / dev_area if dev_area > 0 and n_in >= 3 else 0.0
    quality["inlier_coverage"] = round(coverage, 4)
    if coverage < config.min_inlier_coverage:
        reasons.append("inliers are not spread across the device body")
    corners = np.array([[ref_device_box[0], ref_device_box[1], 1], [ref_device_box[2], ref_device_box[1], 1],
                        [ref_device_box[2], ref_device_box[3], 1], [ref_device_box[0], ref_device_box[3], 1]], float)
    pc = corners @ H.T
    if np.any(pc[:, 2] <= 1e-9):
        reasons.append("device projects behind the camera")
        return False, quality, reasons
    pc = pc[:, :2] / pc[:, 2:3]
    convex = cv2.isContourConvex(pc.astype(np.float32).reshape(-1, 1, 2))
    signed = 0.5 * sum(pc[i, 0] * pc[(i + 1) % 4, 1] - pc[(i + 1) % 4, 0] * pc[i, 1] for i in range(4))
    if not convex or signed <= 0:
        reasons.append("projected device is not a convex, correctly oriented quadrilateral")
    h, w = insp_shape[:2]
    bx0, by0, bx1, by1 = pc[:, 0].min(), pc[:, 1].min(), pc[:, 0].max(), pc[:, 1].max()
    barea = max(1e-9, (bx1 - bx0) * (by1 - by0))
    inside = max(0.0, min(bx1, w) - max(bx0, 0)) * max(0.0, min(by1, h) - max(by0, 0)) / barea
    quality["projected_device_inside_fraction"] = round(inside, 4)
    if 1.0 - inside > config.max_projected_outside_fraction:
        reasons.append("projected device falls outside the inspection image")
    if name == "homography":
        edges = [np.linalg.norm(pc[(i + 1) % 4] - pc[i]) for i in range(4)]
        distortion = max(abs(edges[0] - edges[2]) / max(edges[0], edges[2]), abs(edges[1] - edges[3]) / max(edges[1], edges[3]))
        quality["perspective_distortion"] = round(float(distortion), 4)
        if distortion > config.max_perspective_distortion:
            reasons.append("perspective distortion implausible")
    return not reasons, quality, reasons
