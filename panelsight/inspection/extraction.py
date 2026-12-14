"""Legacy-compatible extraction mode (panelsight.image.v1), preserved from the original prototype.

Sends each image (or its ROI) to the configured provider with the original short-key prompt and writes
one panelsight.image.v1 JSON per image. Extraction is NOT inspection: no reference comparison is done.
Malformed responses fail the image explicitly (they are no longer silently dropped).
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from ..imaging.coordinates import norm1000_to_px
from ..imaging.preprocessing import encode_image, load_image
from ..imaging.roi import crop_with_transform
from ..prompts.templates import build_propose_prompt
from ..providers import create_provider
from ..providers.base import VisionRequest
from ..utils.fsutil import atomic_write_json, safe_name, unique_dir
from ..utils.ids import new_correlation_id
from ..verification.runner import VerificationRunner


async def _extract(settings, paths: list[Path], rois: Optional[dict[str, list[int]]], out_dir: Path) -> list[dict]:
    provider = create_provider(settings)
    try:
        imgs, reqs = [], []
        for k, p in enumerate(paths, 1):
            li = load_image(p, f"image_{k:03d}", settings.max_file_mb, settings.max_pixels)
            roi = (rois or {}).get(li.file_name, [0, 0, li.width, li.height])
            crop, pbox, tf = crop_with_transform(li.rgb, roi, 0, settings.max_long_side)
            data, mime = encode_image(crop, "jpeg", settings.jpeg_quality)
            imgs.append((li, pbox))
            reqs.append(VisionRequest(request_id=f"extract:{li.image_id}", correlation_id=new_correlation_id(),
                                      crop_id=li.image_id, image_id=li.image_id, image_source_path=str(li.path),
                                      roi_type="general", kind="propose", image_bytes=data, mime_type=mime,
                                      prompt=build_propose_prompt(), expected_marks=[], crop_bbox_orig=pbox,
                                      scale=tf.scale, sent_size=(tf.sent_w, tf.sent_h), structured=False))
        outcomes = await VerificationRunner(provider, settings).run(reqs)
        docs = []
        for (li, pbox), o in zip(imgs, outcomes):
            doc = {"schema_version": "panelsight.image.v1",
                   "image": {"file_name": li.file_name, "width_px": li.width, "height_px": li.height,
                             "roi_xyxy_px": pbox}, "detections": [],
                   "status": o.status, "error": o.error, "simulated": provider.simulated}
            if o.ok:
                w, h = pbox[2] - pbox[0], pbox[3] - pbox[1]
                for d in o.response.detections:
                    px = norm1000_to_px(d.b, w, h, "yx")
                    doc["detections"].append({
                        "type": d.k, "text": None if d.k == "device" else d.i,
                        "bbox_xyxy_px": None if px is None else [px[0] + pbox[0], px[1] + pbox[1],
                                                                 px[2] + pbox[0], px[3] + pbox[1]]})
            atomic_write_json(out_dir / f"{safe_name(Path(li.file_name).stem)}.inspection.json", doc)
            docs.append(doc)
        return docs
    finally:
        await provider.aclose()


def run_extraction(settings, paths: list[Path], rois: Optional[dict[str, list[int]]] = None) -> Path:
    from datetime import datetime
    out = unique_dir(settings.resolve(settings.output_dir) / datetime.now().strftime("extract_%Y%m%d_%H%M%S"))
    docs = asyncio.run(_extract(settings, paths, rois, out))
    atomic_write_json(out / "batch_summary.json", {"images": len(docs),
                                                   "ok": sum(1 for d in docs if d["status"] == "OK"),
                                                   "failed": [d["image"]["file_name"] for d in docs if d["status"] != "OK"]})
    return out
