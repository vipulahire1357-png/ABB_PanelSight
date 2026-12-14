"""Writes the inspection evidence folder and ZIP. Never overwrites existing outputs."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from ..domain.models import InspectionResult, Severity
from ..imaging.preprocessing import save_rgb
from ..utils.fsutil import atomic_write_bytes, atomic_write_json, atomic_write_text, safe_name, unique_dir, unique_path

COLORS = {"MATCH": (22, 134, 91), "MISMATCH": (220, 0, 15), "REVIEW": (230, 150, 0), "NONE": (130, 130, 130)}
VERDICT_COLORS = {"PASS": (22, 134, 91), "FAIL": (220, 0, 15), "REVIEW": (230, 150, 0), "ERROR": (110, 110, 110)}
_RANK = {"MISMATCH": 3, "REVIEW": 2, "MATCH": 1, "NOT_EVALUATED": 0}


def candidate_status(res: InspectionResult) -> dict[str, str]:
    st: dict[str, str] = {}
    for c in res.checks:
        for e in c.evidence:
            if e.candidate_id and _RANK.get(c.result, 0) > _RANK.get(st.get(e.candidate_id, "NOT_EVALUATED"), 0):
                st[e.candidate_id] = c.result
    return st


def annotate_image(rgb: np.ndarray, res: InspectionResult, image_id: str) -> np.ndarray:
    out = rgb.copy()
    h, w = out.shape[:2]
    th = max(2, round(max(h, w) / 800))
    fs = max(0.5, max(h, w) / 2200)
    for r in res.rois:
        if r.source_image_id == image_id:
            b = r.bbox_xyxy_px
            cv2.rectangle(out, (b[0], b[1]), (b[2], b[3]), (103, 100, 246), 1, cv2.LINE_AA)
            cv2.putText(out, f"{r.roi_id}:{r.roi_type.value}", (b[0] + 3, max(12, b[1] - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, fs * 0.7, (103, 100, 246), 1, cv2.LINE_AA)
    st = candidate_status(res)
    obs = {o.candidate_id: o for o in res.observations}
    for c in res.candidates:
        if c.image_id != image_id:
            continue
        col = COLORS.get(st.get(c.candidate_id, "NONE"), COLORS["NONE"])
        b = c.bbox_xyxy_px
        cv2.rectangle(out, (b[0], b[1]), (b[2], b[3]), col, th, cv2.LINE_AA)
        o = obs.get(c.candidate_id)
        txt = (o.detected_label or o.status) if o else "no observation"
        (tw, tht), base = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs * 0.6, 1)
        y = b[3] + tht + 6 if b[3] + tht + 8 < h else max(tht + 2, b[1] - 6)
        cv2.rectangle(out, (b[0], y - tht - 3), (b[0] + tw + 4, y + base), (255, 255, 255), -1)
        cv2.putText(out, txt, (b[0] + 2, y), cv2.FONT_HERSHEY_SIMPLEX, fs * 0.6, col, 1, cv2.LINE_AA)
    banner = f"{res.verdict.value}  |  {res.inspection_id}  |  ref {res.reference_id} rev {res.reference_revision}"
    if res.simulated:
        banner += "  |  SIMULATED - NOT FOR RELEASE"
    bh = int(40 * max(1.0, fs))
    cv2.rectangle(out, (0, 0), (w, bh), VERDICT_COLORS[res.verdict.value], -1)
    cv2.putText(out, banner, (10, int(bh * 0.7)), cv2.FONT_HERSHEY_SIMPLEX, fs * 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    return out


def summary(res: InspectionResult) -> dict:
    by_sev: dict[str, int] = {}
    for i in res.issues:
        by_sev[i.severity.value] = by_sev.get(i.severity.value, 0) + 1
    return {
        "schema_version": "panelsight.inspection_summary.v1",
        "inspection_id": res.inspection_id, "verdict": res.verdict.value,
        "execution_state": res.execution_state.value, "release_authorized": res.release_authorized,
        "simulated": res.simulated, "app_mode": res.app_mode, "operator_id": res.operator_id,
        "project_id": res.project_id, "panel_id": res.panel_id, "reference": {
            "id": res.reference_id, "revision": res.reference_revision, "sha256": res.reference_hash,
            "approved": res.reference_approved},
        "provider": res.provider, "model": res.model, "prompt_version": res.prompt_version,
        "created_at": res.created_at, "completed_at": res.completed_at, "reasons": res.verdict_reasons,
        "issue_counts": by_sev,
        "issues": [{"code": i.code.value, "severity": i.severity.value, "message": i.message}
                   for i in res.issues if i.severity != Severity.INFO],
        "checks": {k: sum(1 for c in res.checks if c.result == k) for k in ("MATCH", "MISMATCH", "REVIEW", "NOT_EVALUATED")},
        "images": [{"image_id": i.image_id, "file_name": i.file_name, "sha256": i.sha256} for i in res.images],
        "timings_s": res.timings,
    }


def legacy_image_v1(res: InspectionResult, image_id: str) -> dict:
    """Backwards-compatible panelsight.image.v1 extraction document."""
    im = next(i for i in res.images if i.image_id == image_id)
    rois = [r.bbox_xyxy_px for r in res.rois if r.source_image_id == image_id]
    roi = [min(b[0] for b in rois), min(b[1] for b in rois), max(b[2] for b in rois), max(b[3] for b in rois)] \
        if rois else [0, 0, im.width_px, im.height_px]
    obs = {o.candidate_id: o for o in res.observations}
    dets = []
    for c in res.candidates:
        if c.image_id != image_id:
            continue
        o = obs.get(c.candidate_id)
        text = None if c.kind == "device" else ((o.detected_label or "") if o else "")
        dets.append({"type": c.kind, "text": text, "bbox_xyxy_px": c.bbox_xyxy_px})
    return {"schema_version": "panelsight.image.v1",
            "image": {"file_name": im.file_name, "width_px": im.width_px, "height_px": im.height_px, "roi_xyxy_px": roi},
            "detections": dets}


METRIC_FIELDS = ["request_id", "correlation_id", "crop_id", "roi_type", "status", "attempts", "latency_s",
                 "queue_wait_s", "retry_delay_s", "input_tokens", "output_tokens", "cached_tokens", "thinking_tokens", "error"]


def metrics_csv(res: InspectionResult) -> str:
    buf = io.StringIO()
    wr = csv.DictWriter(buf, fieldnames=METRIC_FIELDS)
    wr.writeheader()
    rt = {c.crop_id: c.roi_type for c in res.crops}
    for m in res.request_metrics:
        d = m.model_dump()
        d["roi_type"] = rt.get(m.crop_id, "")
        wr.writerow({k: ("" if d.get(k) is None else d.get(k)) for k in METRIC_FIELDS})
    buf.write("\n# stage timings (s)\n")
    for k, v in res.timings.items():
        buf.write(f"# {k},{v}\n")
    return buf.getvalue()


def export_inspection(res: InspectionResult, prep, settings) -> Path:
    root = settings.resolve(settings.output_dir)
    out = unique_dir(root / f"inspection_{safe_name(res.inspection_id)}")
    for d in ("original_images", "annotated_images", "crops", "marked_crops", "evidence", "extraction_v1"):
        (out / d).mkdir()
    for img in prep.images:
        stem = f"{img.image_id}_{safe_name(Path(img.file_name).stem, 60)}"
        atomic_write_bytes(out / "original_images" / f"{stem}{Path(img.file_name).suffix.lower()}", img.path.read_bytes())
        save_rgb(out / "annotated_images" / f"{stem}_annotated.jpg", annotate_image(img.rgb, res, img.image_id), 90)
        atomic_write_json(out / "extraction_v1" / f"{stem}.inspection.json", legacy_image_v1(res, img.image_id))
    for pc, rec in zip(prep.crops, res.crops):
        save_rgb(out / "crops" / f"{rec.crop_id}_{rec.roi_type}.png", pc.crop_rgb)
        rec.crop_file = f"crops/{rec.crop_id}_{rec.roi_type}.png"
        if pc.marked_rgb is not None:
            save_rgb(out / "marked_crops" / f"{rec.crop_id}_{rec.roi_type}_marked.png", pc.marked_rgb)
            rec.marked_crop_file = f"marked_crops/{rec.crop_id}_{rec.roi_type}_marked.png"
    imgs = {i.image_id: i for i in prep.images}
    n = 0
    for issue in res.issues:
        if issue.severity == Severity.INFO:
            continue
        for e in issue.evidence:
            if e.bbox_xyxy_px and e.image_id in imgs:
                rgb = imgs[e.image_id].rgb
                b = e.bbox_xyxy_px
                m = 40
                y1, y2 = max(0, b[1] - m), min(rgb.shape[0], b[3] + m)
                x1, x2 = max(0, b[0] - m), min(rgb.shape[1], b[2] + m)
                snip = rgb[y1:y2, x1:x2].copy()
                if snip.size == 0:
                    continue
                cv2.rectangle(snip, (b[0] - x1, b[1] - y1), (b[2] - x1, b[3] - y1), (220, 0, 15), 2)
                n += 1
                fname = f"evidence/{n:03d}_{issue.code.value}_{e.candidate_id or 'region'}.png"
                save_rgb(out / fname, snip)
                e.file = fname
    atomic_write_json(out / "inspection_summary.json", summary(res))
    atomic_write_text(out / "metrics.csv", metrics_csv(res))
    if prep.load_errors:
        atomic_write_json(out / "load_warnings.json", prep.load_errors)
    return out


def export_zip(inspection_dir: Path, dest_dir: Optional[Path] = None) -> Path:
    inspection_dir = Path(inspection_dir)
    if not (inspection_dir / "inspection.json").is_file():
        raise FileNotFoundError(f"{inspection_dir} is not an inspection folder")
    dest = unique_path((dest_dir or inspection_dir.parent) / f"{inspection_dir.name}.zip")
    tmp = dest.with_suffix(".zip.part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(inspection_dir.rglob("*")):
            if p.is_file() and not p.name.startswith(".tmp_"):
                zf.write(p, Path(inspection_dir.name) / p.relative_to(inspection_dir))
    with zipfile.ZipFile(tmp) as zf:
        bad = zf.testzip()
        if bad:
            raise IOError(f"ZIP integrity check failed at {bad}")
    tmp.replace(dest)
    return dest
