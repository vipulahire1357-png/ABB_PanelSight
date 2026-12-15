"""Collision-safe, atomic export of inspection artefacts.

output/run_<timestamp>_<id>/<image_name>/
    original.jpg      orientation-corrected original, no annotations
    source.<ext>      exact input bytes (optional, EXPORT_SOURCE_BYTES)
    annotated.jpg     OpenCV overlay (if available)
    metadata.json     panelsight.perception.v1 result
    metrics.json      metrics including export time
    error.json        only for ERROR results
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2

from .config import Settings
from .engine import InspectionResult
from .image_processing import SUPPORTED_FORMATS
from .redaction import redact
from .schemas import ProcessingStatus

_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name: str, default: str = "image") -> str:
    stem = Path(name).stem if name else default
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or default
    if stem.upper() in _WINDOWS_RESERVED:
        stem = f"_{stem}"
    return stem[:80]


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write to a temp file in the same folder then atomically rename; never overwrite."""
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite {path}")
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def atomic_write_json(path: Path, obj: Any, secrets: list[str] | None = None) -> None:
    text = json.dumps(obj, indent=2, ensure_ascii=False)
    if secrets:
        text = redact(text, secrets)
    atomic_write_bytes(path, text.encode("utf-8"))


def create_run_dir(output_root: Path) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    for _ in range(10):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = output_root / f"run_{stamp}_{uuid.uuid4().hex[:8]}"
        try:
            path.mkdir(parents=False, exist_ok=False)
            return path
        except FileExistsError:
            continue
    raise RuntimeError("Could not create a unique run directory")


def unique_child_dir(parent: Path, name: str) -> Path:
    base = safe_name(name)
    for i in range(1, 10_000):
        candidate = parent / (base if i == 1 else f"{base}_{i}")
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise RuntimeError(f"Could not create a unique folder for {name}")


def _jpeg(bgr, quality: int = 95) -> bytes:
    ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return buf.tobytes()


def export_inspection(result: InspectionResult, run_dir: Path, settings: Settings) -> Path:
    """Export one inspection into a new, unique sub-folder of run_dir."""
    started = time.perf_counter()
    p = result.perception
    secrets = settings.secrets()
    name = p.image.name if p.image else "unreadable_image"
    folder = unique_child_dir(run_dir, name)
    if result.original_rgb is not None:
        atomic_write_bytes(folder / "original.jpg", _jpeg(cv2.cvtColor(result.original_rgb, cv2.COLOR_RGB2BGR)))
    if settings.export_source_bytes and result.source_bytes is not None:
        ext = SUPPORTED_FORMATS.get(result.source_format or "", ".bin")
        atomic_write_bytes(folder / f"source{ext}", result.source_bytes)
    if result.annotated_bgr is not None:
        atomic_write_bytes(folder / "annotated.jpg", _jpeg(result.annotated_bgr))
    atomic_write_json(folder / "metadata.json", p.model_dump(mode="json"), secrets)
    if p.status == ProcessingStatus.ERROR and p.error is not None:
        atomic_write_json(folder / "error.json", {
            "inspection_id": p.inspection_id, "timestamp": p.timestamp,
            "image": name, "error": p.error.model_dump(mode="json")}, secrets)
    metrics = p.metrics.model_dump(mode="json")
    metrics["export_s"] = round(time.perf_counter() - started, 6)
    p.metrics.export_s = metrics["export_s"]
    atomic_write_json(folder / "metrics.json", {"inspection_id": p.inspection_id, "status": p.status.value,
                                                "metrics": metrics}, secrets)
    return folder
