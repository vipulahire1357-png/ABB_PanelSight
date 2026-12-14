"""End-to-end inspection pipeline: load -> quality -> ROIs -> candidates -> crops -> Set-of-Mark ->
requests -> concurrent verification -> strict validation -> association -> Golden Reference comparison ->
verdict -> persistence -> export."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Optional, Sequence

import numpy as np

from .. import __version__
from ..caching.prompt_cache import ContextCacheManager
from ..detection.candidates import propose_label_boxes, propose_rois
from ..domain.models import (Candidate, CandidateObservation, CropRecord, ImageRecord, InspectionResult, Mark,
                             RequestMetric, Roi, RoiType, ROW_ROI_TYPES, Verdict)
from ..domain.reference import GoldenReference, load_reference
from ..domain.observation import (CoordinateTransform, ObjectAssociation, ObservationDocument,
                                  ObservationEvidence, ObservationImage, ObservationROI, ObservedObject)
from ..imaging.coordinates import center_inside, norm1000_to_px, px_to_norm1000
from ..imaging.preprocessing import LoadedImage, encode_image, load_image
from ..imaging.quality import assess_quality
from ..imaging.roi import InvalidRoiError, crop_with_transform, validate_bbox
from ..imaging.set_of_mark import draw_marks, order_boxes
from ..prompts.templates import PROMPT_VERSION, RULES_HASH, build_observe_prompt, build_propose_prompt
from ..providers import create_provider
from ..providers.base import VisionProvider, VisionRequest
from ..utils.fsutil import canonical_json, sha256_text
from ..utils.ids import new_correlation_id, new_inspection_id, utc_now, validate_identifier
from ..verification.runner import CropOutcome, VerificationRunner
from ..verification.schema import observation_json_schema
from .engine import FailedCrop, evaluate

log = logging.getLogger("panelsight.pipeline")
ProgressCb = Callable[[str, int, int], None]


@dataclass
class PipelineOptions:
    crop_mode: Literal["tight", "full_image"] = "tight"
    mark_mode: Literal["visual", "coordinates"] = "visual"
    structured: bool = True
    use_cache: bool = True
    vision_proposals: bool = False

    @classmethod
    def from_settings(cls, s) -> "PipelineOptions":
        return cls(mark_mode="visual" if s.enable_set_of_mark else "coordinates", use_cache=s.enable_context_cache,
                   vision_proposals=s.enable_vision_proposals)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class PreparedCrop:
    record: CropRecord
    crop_rgb: np.ndarray
    marked_rgb: Optional[np.ndarray]
    image_bytes: bytes
    mime: str
    mark_coords: Optional[dict[int, list[int]]] = None


@dataclass
class PreparedInspection:
    inspection_id: str
    operator_id: str
    project_id: str
    panel_id: str
    reference: Optional[GoldenReference]
    reference_hash: str
    images: list[LoadedImage]
    image_records: list[ImageRecord]
    rois: list[Roi] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    crops: list[PreparedCrop] = field(default_factory=list)
    options: PipelineOptions = field(default_factory=PipelineOptions)
    created_at: str = field(default_factory=utc_now)
    timings: dict[str, float] = field(default_factory=dict)
    load_errors: list[str] = field(default_factory=list)
    device_hint: Optional[str] = None

    def image(self, image_id: str) -> LoadedImage:
        return next(i for i in self.images if i.image_id == image_id)


@dataclass
class ExtractionExecution:
    provider: VisionProvider
    fingerprint: str
    cache_handles: dict[str, Any]
    timings: dict[str, float]
    observations: list[CandidateObservation]
    failed: list["FailedCrop"]
    metrics: list[RequestMetric]
    prompt_hash: str
    any_success: bool


class InspectionPipeline:
    def __init__(self, settings, provider: Optional[VisionProvider] = None, db=None):
        self.s = settings
        self._provider = provider
        self.db = db
        self.cache = ContextCacheManager(ttl_s=settings.gemini_cache_ttl_s)

    @property
    def provider(self) -> VisionProvider:
        if self._provider is None:
            self._provider = create_provider(self.s)
        return self._provider

    # ------------------------------------------------------------------ preparation
    def load_images(self, paths: Sequence[Path]) -> tuple[list[LoadedImage], list[ImageRecord], list[str]]:
        loaded, records, errors = [], [], []
        seen: set[str] = set()
        for p in paths:
            image_id = f"image_{len(loaded) + 1:03d}"
            try:
                li = load_image(Path(p), image_id, self.s.max_file_mb, self.s.max_pixels)
            except Exception as exc:
                errors.append(str(exc))
                continue
            if li.sha256 in seen:
                errors.append(f"{li.file_name}: duplicate of an already selected image (identical content) - skipped")
                continue
            seen.add(li.sha256)
            q = assess_quality(li.rgb, self.s.min_image_side) if self.s.enable_image_quality_check else None
            loaded.append(li)
            records.append(ImageRecord(image_id=image_id, file_name=li.file_name, source_path=li.file_name,
                                       sha256=li.sha256, width_px=li.width, height_px=li.height, quality=q))
        return loaded, records, errors

    def auto_rois(self, img: LoadedImage, start_index: int = 1) -> list[Roi]:
        rois = []
        for k, prop in enumerate(propose_rois(img.rgb)):
            try:
                bbox = validate_bbox(prop["bbox"], img.width, img.height)
            except InvalidRoiError:
                continue
            rois.append(Roi(roi_id=f"roi_{start_index + k:03d}", source_image_id=img.image_id,
                            roi_type=RoiType(prop["roi_type"]), bbox_xyxy_px=bbox, padding_px=self.s.crop_padding_px,
                            source="auto_opencv"))
        return rois

    def prepare(self, image_paths: Sequence[Path], reference: Optional[GoldenReference | Path], operator_id: str,
                project_id: str, panel_id: str, inspection_id: Optional[str] = None,
                rois: Optional[list[dict]] = None, options: Optional[PipelineOptions] = None,
                device_hint: Optional[str] = None) -> PreparedInspection:
        t0 = time.perf_counter()
        ref = (reference if isinstance(reference, GoldenReference) else load_reference(Path(reference), self.s.app_mode)) \
            if reference is not None else None
        if ref is not None and self.s.app_mode == "production" and not ref.is_approved:
            raise ValueError("Production mode requires an approved Golden Reference.")
        opts = options or PipelineOptions.from_settings(self.s)
        loaded, records, errors = self.load_images(image_paths)
        if not loaded:
            raise ValueError("No readable images: " + "; ".join(errors))
        prep = PreparedInspection(
            inspection_id=validate_identifier(inspection_id or new_inspection_id(), "inspection ID"),
            operator_id=validate_identifier(operator_id, "operator ID"),
            project_id=validate_identifier(project_id, "project ID"),
            panel_id=validate_identifier(panel_id, "panel ID"),
            reference=ref, reference_hash=ref.content_hash() if ref else "", images=loaded, image_records=records,
            options=opts, load_errors=errors, device_hint=device_hint)
        prep.timings["load_quality_s"] = time.perf_counter() - t0
        t1 = time.perf_counter()
        prep.rois = self.make_rois(prep, rois)
        prep.timings["roi_s"] = time.perf_counter() - t1
        t2 = time.perf_counter()
        prep.candidates = self.make_candidates(prep)
        prep.timings["candidate_s"] = time.perf_counter() - t2
        t3 = time.perf_counter()
        prep.crops = self.build_crops(prep)
        prep.timings["crop_mark_s"] = time.perf_counter() - t3
        return prep

    def make_rois(self, prep: PreparedInspection, rois: Optional[list[dict]]) -> list[Roi]:
        """rois: list of {image_index|image_id|file_name, roi_type, bbox} or None for automatic proposals."""
        out: list[Roi] = []
        if rois is None:
            for img in prep.images:
                out.extend(self.auto_rois(img, len(out) + 1))
            return out
        for spec in rois:
            img = self._resolve_image(prep, spec)
            bbox = validate_bbox(spec["bbox"], img.width, img.height)
            out.append(Roi(roi_id=f"roi_{len(out) + 1:03d}", source_image_id=img.image_id,
                           roi_type=RoiType(spec["roi_type"]), bbox_xyxy_px=bbox,
                           padding_px=int(spec.get("padding_px", self.s.crop_padding_px)),
                           source=spec.get("source", "manual")))
        return out

    @staticmethod
    def _resolve_image(prep: PreparedInspection, spec: dict) -> LoadedImage:
        if "image_id" in spec:
            return prep.image(spec["image_id"])
        if "image_index" in spec:
            return prep.images[int(spec["image_index"])]
        if "file_name" in spec:
            return next(i for i in prep.images if i.file_name == spec["file_name"])
        if len(prep.images) == 1:
            return prep.images[0]
        raise ValueError("ROI spec must identify its image")

    def make_candidates(self, prep: PreparedInspection) -> list[Candidate]:
        cands: list[Candidate] = []
        counters = {"ferrule": 0, "device": 0, "device_id_label": 0}

        def add(img_id, roi_id, kind, bbox, source):
            counters[kind] += 1
            prefix = {"ferrule": "ferrule", "device": "device", "device_id_label": "devid"}[kind]
            cands.append(Candidate(candidate_id=f"{prefix}_{counters[kind]:03d}", image_id=img_id, roi_id=roi_id,
                                   kind=kind, bbox_xyxy_px=list(map(int, bbox)), source=source))

        ferrule_rois = [r for r in prep.rois if r.roi_type == RoiType.FERRULE]
        container_types = ROW_ROI_TYPES | {RoiType.SUSPECTED_MISMATCH, RoiType.GENERAL}
        used_ferrule_rois: set[str] = set()
        for r in prep.rois:
            if r.status != "ready":
                continue
            if r.roi_type == RoiType.DEVICE:
                add(r.source_image_id, r.roi_id, "device", r.bbox_xyxy_px, "roi")
            elif r.roi_type == RoiType.DEVICE_ID:
                add(r.source_image_id, r.roi_id, "device_id_label", r.bbox_xyxy_px, "roi")
            elif r.roi_type in container_types:
                manual = [f for f in ferrule_rois if f.source_image_id == r.source_image_id
                          and center_inside(f.bbox_xyxy_px, r.bbox_xyxy_px)]
                if manual:
                    for f in manual:
                        add(r.source_image_id, r.roi_id, "ferrule", f.bbox_xyxy_px, "manual")
                        used_ferrule_rois.add(f.roi_id)
                else:
                    img = prep.image(r.source_image_id)
                    for b in propose_label_boxes(img.rgb, r.bbox_xyxy_px):
                        add(r.source_image_id, r.roi_id, "ferrule", b, "opencv")
        for f in ferrule_rois:  # standalone ferrule ROIs become their own supplementary crop
            if f.roi_id not in used_ferrule_rois:
                add(f.source_image_id, f.roi_id, "ferrule", f.bbox_xyxy_px, "manual")
        return cands

    def _reading_order(self, prep: PreparedInspection, roi_type: str) -> str:
        row = prep.reference.row_for(roi_type) if prep.reference else None
        return row.reading_order if row else "left_to_right"

    def build_crops(self, prep: PreparedInspection) -> list[PreparedCrop]:
        opts = prep.options
        crops: list[PreparedCrop] = []
        pad_min = 30 if opts.mark_mode == "visual" else 0
        groups: list[tuple[str, list[Roi], list[int], str, int]] = []  # (image_id, rois, bbox, roi_type, pad)
        if opts.crop_mode == "full_image":
            for img in prep.images:
                rs = [r for r in prep.rois if r.source_image_id == img.image_id and r.status == "ready"]
                if rs:
                    groups.append((img.image_id, rs, [0, 0, img.width, img.height], "full_image", 0))
        else:
            for r in prep.rois:
                if r.status != "ready":
                    continue
                if r.roi_type == RoiType.FERRULE and any(c.roi_id != r.roi_id and c.bbox_xyxy_px == r.bbox_xyxy_px
                                                         for c in prep.candidates):
                    continue  # ferrule ROI consumed by a row
                groups.append((r.source_image_id, [r], r.bbox_xyxy_px, r.roi_type.value,
                               max(r.padding_px, pad_min)))
        for image_id, rs, bbox, roi_type, pad in groups:
            img = prep.image(image_id)
            roi_ids = [r.roi_id for r in rs]
            cands = [c for c in prep.candidates if c.roi_id in roi_ids]
            if not cands:
                continue
            crop_rgb, pbox, tf = crop_with_transform(img.rgb, bbox, pad, self.s.max_long_side)
            order = order_boxes([(c.candidate_id, c.bbox_xyxy_px) for c in cands],
                                self._reading_order(prep, roi_type))
            by_id = {c.candidate_id: c for c in cands}
            marks = []
            for k, cid in enumerate(order, 1):
                cb = tf.to_crop(by_id[cid].bbox_xyxy_px)
                cb = [max(0, min(tf.sent_w, cb[0])), max(0, min(tf.sent_h, cb[1])),
                      max(0, min(tf.sent_w, cb[2])), max(0, min(tf.sent_h, cb[3]))]
                marks.append(Mark(mark=k, candidate_id=cid, bbox_xyxy_px=by_id[cid].bbox_xyxy_px, bbox_crop_px=cb))
            marked = None
            coords = None
            if opts.mark_mode == "visual":
                marked = draw_marks(crop_rgb, [(m.mark, m.bbox_crop_px) for m in marks],
                                    self.s.som_line_thickness, self.s.som_font_scale)
                send = marked
            else:
                send = crop_rgb
                coords = {m.mark: px_to_norm1000(m.bbox_crop_px, tf.sent_w, tf.sent_h, "yx") for m in marks}
            data, mime = encode_image(send, self.s.crop_encoding, self.s.jpeg_quality)
            q = assess_quality(crop_rgb, min_side=16) if self.s.enable_image_quality_check else None
            rec = CropRecord(crop_id=f"crop_{len(crops) + 1:03d}", source_image_id=image_id, roi_ids=roi_ids,
                             roi_type=roi_type, bbox_xyxy_px=pbox, padding_px=pad, scale=round(tf.scale, 6),
                             sent_size_px=[tf.sent_w, tf.sent_h], marks=marks, mark_mode=opts.mark_mode, quality=q)
            crops.append(PreparedCrop(rec, crop_rgb, marked, data, mime, coords))
        return crops

    # ------------------------------------------------------------------ fingerprint / idempotency
    def job_fingerprint(self, prep: PreparedInspection) -> str:
        return sha256_text(canonical_json({
            "reference_hash": prep.reference_hash,
            "images": sorted(i.sha256 for i in prep.images),
            "rois": sorted((prep.image(r.source_image_id).sha256, r.roi_type.value, r.bbox_xyxy_px) for r in prep.rois),
            "provider": self.s.vision_provider, "model": self.provider.model, "prompt_version": PROMPT_VERSION,
            "options": prep.options.as_dict()}))

    # ------------------------------------------------------------------ execution
    def _requests(self, prep: PreparedInspection) -> list[VisionRequest]:
        ref = prep.reference
        ctx = ref.structural_context() if ref and self.s.reference_context_mode == "structure" else ""
        if not ref and prep.device_hint:
            ctx = f"Device class hint (not an expected result): {prep.device_hint}."
        cache_scope = ref.reference_id if ref else f"extraction:{prep.project_id}"
        reqs = []
        for pc in prep.crops:
            rec = pc.record
            marks = [m.mark for m in rec.marks]
            candidate_by_id = {candidate.candidate_id: candidate for candidate in prep.candidates}
            mark_kinds = {mark.mark: candidate_by_id[mark.candidate_id].kind for mark in rec.marks}
            prompt = build_observe_prompt(ctx, rec.roi_type, marks, pc.mark_coords, rec.crop_id, mark_kinds)
            img = prep.image(rec.source_image_id)
            reqs.append(VisionRequest(
                request_id=f"{prep.inspection_id}:{rec.crop_id}", correlation_id=new_correlation_id(),
                crop_id=rec.crop_id, image_id=rec.source_image_id, image_source_path=str(img.path),
                roi_type=rec.roi_type, kind="observe", image_bytes=pc.image_bytes, mime_type=pc.mime, prompt=prompt,
                expected_marks=marks, mark_boxes_orig={m.mark: m.bbox_xyxy_px for m in rec.marks},
                crop_bbox_orig=rec.bbox_xyxy_px, scale=rec.scale, sent_size=tuple(rec.sent_size_px),
                structured=prep.options.structured,
                response_schema=observation_json_schema(marks) if prep.options.structured else None,
                cache_scope=cache_scope, reference_hash=prep.reference_hash,
                candidate_kinds=mark_kinds))
        return reqs

    async def _vision_propose(self, prep: PreparedInspection, runner: VerificationRunner) -> int:
        """First-pass proposals; reference-free extraction may add object classes alongside OCR candidates."""
        empty = [r for r in prep.rois if r.roi_type in ROW_ROI_TYPES | {RoiType.SUSPECTED_MISMATCH, RoiType.GENERAL}
                 and r.status == "ready" and (
                     not any(c.roi_id == r.roi_id for c in prep.candidates)
                     or (prep.reference is None and not any(
                         c.roi_id == r.roi_id and c.kind in ("device", "device_id_label")
                         for c in prep.candidates))))]
        if not empty:
            return 0
        reqs = []
        for r in empty:
            img = prep.image(r.source_image_id)
            crop_rgb, pbox, tf = crop_with_transform(img.rgb, r.bbox_xyxy_px, 0, self.s.max_long_side)
            data, mime = encode_image(crop_rgb, self.s.crop_encoding, self.s.jpeg_quality)
            reqs.append(VisionRequest(request_id=f"{prep.inspection_id}:propose:{r.roi_id}",
                                      correlation_id=new_correlation_id(), crop_id=f"propose_{r.roi_id}",
                                      image_id=img.image_id, image_source_path=str(img.path), roi_type=r.roi_type.value,
                                      kind="propose", image_bytes=data, mime_type=mime, prompt=build_propose_prompt(),
                                      expected_marks=[], crop_bbox_orig=pbox, scale=tf.scale,
                                      sent_size=(tf.sent_w, tf.sent_h), structured=False))
        added = 0
        for r, out in zip(empty, await runner.run(reqs)):
            if not out.ok:
                continue
            img = prep.image(r.source_image_id)
            x0, y0, x1, y1 = out.request.crop_bbox_orig
            for d in out.response.detections:
                if d.k not in ("device", "device_id_label", "ferrule"):
                    continue
                px = norm1000_to_px(d.b, x1 - x0, y1 - y0, "yx")
                if px is None:
                    continue  # malformed box: recorded nowhere as evidence, never fabricated
                absolute_box = [px[0] + x0, px[1] + y0, px[2] + x0, px[3] + y0]
                if any(c.roi_id == r.roi_id and c.kind == d.k and c.bbox_xyxy_px == absolute_box
                       for c in prep.candidates):
                    continue
                prefix = {"device": "device", "device_id_label": "devid", "ferrule": "ferrule"}[d.k]
                n = sum(1 for c in prep.candidates if c.kind == d.k) + 1
                prep.candidates.append(Candidate(candidate_id=f"{prefix}_{n:03d}", image_id=img.image_id, roi_id=r.roi_id,
                                                 kind=d.k, source="vision",
                                                 bbox_xyxy_px=absolute_box))
                added += 1
        if added:
            prep.crops = self.build_crops(prep)
        return added

    async def _run_extraction(self, prep: PreparedInspection, cancel_event=None, progress=None) -> ExtractionExecution:
        """Shared provider execution, validation and observation mapping for both workflows."""
        t_total = time.perf_counter()
        cancel_event = cancel_event or threading.Event()
        prog = progress or (lambda stage, done, total: None)
        provider = self.provider
        fingerprint = self.job_fingerprint(prep)
        cache_handles: dict[str, Any] = {}
        timings = dict(prep.timings)

        def on_progress(done, total, outcome: CropOutcome):
            prog(f"Verifying crops ({outcome.request.crop_id}: {outcome.status})", done, total)

        runner = VerificationRunner(provider, self.s, self.cache, cancel_event, on_progress)
        if prep.options.vision_proposals:
            prog("Detecting objects", 0, 1)
            await self._vision_propose(prep, runner)
        requests = self._requests(prep)
        cache_scope = prep.reference.reference_id if prep.reference else f"extraction:{prep.project_id}"
        cache_hash = prep.reference_hash or fingerprint
        if prep.options.use_cache and requests:
            prog("Preparing context cache", 0, len(requests))
            t = time.perf_counter()
            handle = await provider.prepare_cache(requests[0].prompt, cache_scope, cache_hash, self.cache)
            if handle:
                cache_handles[cache_scope] = handle
            timings["cache_prepare_s"] = time.perf_counter() - t
        prog("Verifying crops", 0, len(requests))
        t = time.perf_counter()
        outcomes = await runner.run(requests, cache_handles)
        timings["verification_s"] = time.perf_counter() - t

        crop_by_id = {pc.record.crop_id: pc.record for pc in prep.crops}
        candidate_observations: list[CandidateObservation] = []
        failed: list[FailedCrop] = []
        metrics: list[RequestMetric] = []
        for outcome in outcomes:
            rec = crop_by_id[outcome.request.crop_id]
            metrics.append(RequestMetric(
                request_id=outcome.request.request_id, correlation_id=outcome.request.correlation_id,
                crop_id=rec.crop_id, status=outcome.status, attempts=outcome.attempts,
                latency_s=round(outcome.latency_s, 4), queue_wait_s=round(outcome.queue_wait_s, 4),
                retry_delay_s=round(outcome.retry_delay_s, 4), input_tokens=outcome.usage.input_tokens,
                output_tokens=outcome.usage.output_tokens, cached_tokens=outcome.usage.cached_tokens,
                thinking_tokens=outcome.usage.thinking_tokens, error=outcome.error))
            if not outcome.ok:
                failed.append(FailedCrop(rec.crop_id, rec.source_image_id, rec.roi_ids, outcome.status,
                                         outcome.issue_code or "PROVIDER_ERROR", outcome.error or ""))
                continue
            mark_to_candidate = {mark.mark: mark.candidate_id for mark in rec.marks}
            for observation in outcome.response.observations:
                candidate_observations.append(CandidateObservation(
                    candidate_id=mark_to_candidate[observation.mark], crop_id=rec.crop_id,
                    mark=observation.mark, status=observation.status,
                    detected_label=observation.detected_label, terminal_label=observation.terminal_label,
                    orientation=observation.orientation, issue=observation.issue))
        timings["extract_total_s"] = time.perf_counter() - t_total
        prompt_hash = requests[0].prompt.prefix_hash if requests else sha256_text("")
        return ExtractionExecution(
            provider=provider, fingerprint=fingerprint, cache_handles=cache_handles, timings=timings,
            observations=candidate_observations, failed=failed, metrics=metrics, prompt_hash=prompt_hash,
            any_success=any(outcome.ok for outcome in outcomes))

    def observation_document(self, prep: PreparedInspection, execution: ExtractionExecution) -> ObservationDocument:
        observations_by_candidate = {item.candidate_id: item for item in execution.observations}
        candidate_evidence: dict[str, list[ObservationEvidence]] = {}
        transforms = []
        for crop in prep.crops:
            transforms.append(CoordinateTransform(
                crop_id=crop.record.crop_id, image_id=crop.record.source_image_id,
                source_bbox_xyxy_px=crop.record.bbox_xyxy_px, scale=crop.record.scale,
                sent_size_px=crop.record.sent_size_px))
            for mark in crop.record.marks:
                candidate_evidence.setdefault(mark.candidate_id, []).append(ObservationEvidence(
                    image_id=crop.record.source_image_id, crop_id=crop.record.crop_id,
                    candidate_id=mark.candidate_id, bbox_xyxy_px=mark.bbox_xyxy_px, mark=mark.mark))

        objects = []
        associations = []
        for candidate in prep.candidates:
            observed = observations_by_candidate.get(candidate.candidate_id)
            status = observed.status if observed else ("UNREADABLE" if execution.failed else "NOT_VISIBLE")
            label = observed.detected_label if observed and observed.status == "READABLE" else None
            stable_seed = f"{prep.image(candidate.image_id).sha256}:{candidate.kind}:{candidate.bbox_xyxy_px}"
            object_id = "obj_" + sha256_text(stable_seed)[:16]
            evidence = candidate_evidence.get(candidate.candidate_id, [])
            obj = ObservedObject(
                object_id=object_id, candidate_id=candidate.candidate_id, image_id=candidate.image_id,
                object_class=candidate.kind, ocr_text=label, status=status,
                orientation=observed.orientation if observed else "UNKNOWN",
                terminal_label=observed.terminal_label if observed else None,
                bbox_xyxy_px=candidate.bbox_xyxy_px, evidence=evidence,
                uncertainty=observed.issue if observed else ("NO_OBSERVATION" if not execution.failed else "PROVIDER_ERROR"))
            objects.append(obj)
            if observed and observed.terminal_label:
                associations.append(ObjectAssociation(
                    association_id=f"assoc_{object_id}_terminal", relation="ferrule_to_terminal",
                    source_object_id=object_id, target_label=observed.terminal_label, state="UNVERIFIED",
                    basis="Terminal marking read in the same crop; physical connectivity is not established.",
                    evidence=evidence))

        images = [ObservationImage(
            image_id=image.image_id, file_name=image.file_name, sha256=image.sha256,
            width_px=image.width_px, height_px=image.height_px,
            quality=image.quality.model_dump(mode="json") if image.quality else None)
            for image in prep.image_records]
        rois = [ObservationROI(
            roi_id=roi.roi_id, image_id=roi.source_image_id, roi_type=roi.roi_type.value,
            bbox_xyxy_px=roi.bbox_xyxy_px, source=roi.source) for roi in prep.rois]
        issue_text = list(prep.load_errors)
        issue_text.extend(f"{failed.crop_id}: {failed.error}" for failed in execution.failed)
        for image in prep.image_records:
            if image.quality:
                issue_text.extend(image.quality.warnings)
        device_identity = next((obj.ocr_text for obj in objects
                                if obj.object_class == "device_id_label" and obj.ocr_text), None)
        return ObservationDocument(
            engine_version=__version__, extraction_id=prep.inspection_id,
            created_at=prep.created_at, completed_at=utc_now(), images=images, rois=rois,
            coordinate_transforms=transforms, device_hint=prep.device_hint, device_identity=device_identity,
            objects=objects, associations=associations,
            coverage="PARTIAL" if execution.failed or prep.load_errors else "UNKNOWN",
            issues=issue_text,
            provider=getattr(execution.provider, "active_provider", execution.provider.name),
            model=execution.provider.model, simulated=execution.provider.simulated,
            timings={key: round(value, 4) for key, value in execution.timings.items()},
            request_metrics=[metric.model_dump(mode="json") for metric in execution.metrics])

    async def extract_async(self, prep: PreparedInspection, cancel_event=None, progress=None) -> ObservationDocument:
        execution = await self._run_extraction(prep, cancel_event, progress)
        return self.observation_document(prep, execution)

    def extract(self, image_path: Path, roi: list[int], device_hint: Optional[str] = None,
                operator_id: str = "local", project_id: str = "unassigned", panel_id: str = "unassigned",
                extraction_id: Optional[str] = None, progress=None):
        """Run reference-free extraction and return its schema and image artifacts."""
        options = PipelineOptions.from_settings(self.s)
        options.vision_proposals = True
        prep = self.prepare([Path(image_path)], None, operator_id=operator_id, project_id=project_id,
                            panel_id=panel_id, inspection_id=extraction_id,
                            rois=[{"image_index": 0, "roi_type": "general", "bbox": roi}],
                            options=options, device_hint=device_hint)

        async def _go():
            try:
                execution = await self._run_extraction(prep, progress=progress)
                document = self.observation_document(prep, execution)
                from PIL import Image, ImageDraw
                import io
                source = prep.images[0].rgb
                canvas = Image.fromarray(source).convert("RGB")
                draw = ImageDraw.Draw(canvas)
                for item in document.objects:
                    x1, y1, x2, y2 = item.bbox_xyxy_px
                    draw.rectangle((x1, y1, x2, y2), outline="#D18A00", width=max(2, canvas.width // 900))
                buf = io.BytesIO()
                canvas.save(buf, format="PNG")
                crop_buf = io.BytesIO()
                Image.fromarray(source).crop(tuple(roi)).save(crop_buf, format="PNG")
                return {"observation": document, "annotated_image": buf.getvalue(),
                        "cropped_image": crop_buf.getvalue(), "prepared": prep}
            finally:
                await self.aclose()
        return asyncio.run(_go())

    async def execute(self, prep: PreparedInspection, cancel_event: Optional[threading.Event] = None,
                      progress: Optional[ProgressCb] = None) -> InspectionResult:
        t_start = time.perf_counter()
        if prep.reference is None:
            raise ValueError("Comparison requires a Golden Reference; call extract() for reference-free extraction.")
        execution = await self._run_extraction(prep, cancel_event, progress)
        provider = execution.provider
        observations = execution.observations
        timings = execution.timings
        if progress:
            progress("Comparing with Golden Reference", len(execution.metrics), len(execution.metrics))
        t_eval = time.perf_counter()
        ev = evaluate(prep.reference, prep.rois, prep.candidates, observations, execution.failed,
                      prep.image_records, self.s.app_mode, provider.simulated,
                      cancelled=bool(cancel_event and cancel_event.is_set()), any_success=execution.any_success)
        timings["evaluation_s"] = time.perf_counter() - t_eval
        timings["execute_total_s"] = time.perf_counter() - t_start
        prompt_hash = execution.prompt_hash
        return InspectionResult(
            app_version=__version__, inspection_id=prep.inspection_id, job_fingerprint=execution.fingerprint,
            operator_id=prep.operator_id, project_id=prep.project_id, panel_id=prep.panel_id,
            created_at=prep.created_at, completed_at=utc_now(), app_mode=self.s.app_mode,
            simulated=provider.simulated, provider=getattr(provider, "active_provider", provider.name), model=provider.model,
            prompt_version=PROMPT_VERSION, prompt_hash=prompt_hash, reference_id=prep.reference.reference_id,
            reference_revision=prep.reference.revision, reference_hash=prep.reference_hash,
            reference_approved=prep.reference.is_approved, execution_state=ev.execution_state, verdict=ev.verdict,
            release_authorized=ev.release_authorized, verdict_reasons=ev.reasons, images=prep.image_records,
            rois=prep.rois, candidates=prep.candidates, crops=[pc.record for pc in prep.crops],
            observations=observations, observation_document=self.observation_document(prep, execution),
            checks=ev.checks, issues=ev.issues, request_metrics=execution.metrics,
            timings={k: round(v, 4) for k, v in timings.items()},
            cache={"enabled": prep.options.use_cache, "explicit_handle_used": bool(execution.cache_handles),
                   "rules_hash": RULES_HASH, **self.cache.stats.as_dict(),
                   "provider_capabilities": provider.capabilities.as_dict(),
                   "failover_events": getattr(provider, "failover_events", [])},
            options=prep.options.as_dict())

    # ------------------------------------------------------------------ full run
    def check_idempotency(self, prep: PreparedInspection) -> Optional[InspectionResult]:
        if self.db is None:
            return None
        fp_existing = self.db.get_fingerprint(prep.inspection_id)
        if fp_existing is None:
            return None
        if fp_existing == self.job_fingerprint(prep):
            return self.db.load_result(prep.inspection_id)
        from ..storage.db import DuplicateInspectionError
        raise DuplicateInspectionError(f"Inspection ID {prep.inspection_id} already used for a different job. "
                                       "Use a new inspection ID.")

    async def run_async(self, prep: PreparedInspection, cancel_event=None, progress=None,
                        export: bool = True) -> InspectionResult:
        existing = self.check_idempotency(prep)
        if existing is not None:
            log.info("idempotent re-submit of %s: returning stored result", prep.inspection_id)
            return existing
        res = await self.execute(prep, cancel_event, progress)
        if export:
            from ..reporting.exporter import export_inspection
            t = time.perf_counter()
            if progress:
                progress("Saving evidence and reports", 1, 1)
            out = export_inspection(res, prep, self.s)
            res.timings["export_s"] = round(time.perf_counter() - t, 4)
            res.output_dir = str(out)
            from ..utils.fsutil import atomic_write_json
            atomic_write_json(out / "inspection.json", res.model_dump(mode="json"))
        if self.db is not None:
            self.db.save_result(res)
        return res

    def run(self, prep: PreparedInspection, cancel_event=None, progress=None, export: bool = True) -> InspectionResult:
        async def _go():
            try:
                return await self.run_async(prep, cancel_event, progress, export)
            finally:
                await self.aclose()
        return asyncio.run(_go())

    async def aclose(self) -> None:
        if self._provider is not None:
            await self._provider.aclose()
            self._provider = None
