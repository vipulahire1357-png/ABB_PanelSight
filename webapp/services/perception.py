"""Adapter to the existing Phase 1 inspection engine."""
import asyncio
import io
import logging
import time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from django.conf import settings as django_settings
from inspection_engine import (AdvancedInspectionEngine, AdvancedInspectionOptions, InspectionEngine,
                               InspectionOptions, load_settings)
from inspection_engine.annotation import annotate, annotate_v2
from inspection_engine.image_processing import load_image
from inspection_engine.schemas import PerceptionResult
from .admission import admit
from ..observability import measure
from .hierarchy import is_hierarchical

log = logging.getLogger(__name__)

def load_web_engine_settings():
    """Resolve the same project configuration in web requests and queue workers."""
    env_file = Path(django_settings.BASE_DIR) / ".env"
    return load_settings(env_file=env_file if env_file.is_file() else None, use_dotenv=env_file.is_file())


def _settings():
    return load_web_engine_settings()

def decode_upload(data: bytes, filename: str):
    engine_settings = _settings()
    loaded = load_image(data, settings=engine_settings, name=Path(filename).name)
    return loaded

def crop_png(loaded, box: dict) -> bytes:
    try:
        values = [box[k] for k in ("x", "y", "width", "height")]
        if any(isinstance(value, bool) or not isinstance(value, int) for value in values):
            raise ValueError("Crop coordinates must be integer image pixels.")
        x, y, width, height = values
    except (KeyError, TypeError, ValueError):
        raise ValueError("Confirm a valid crop before generating the reference.") from None
    image_width, image_height = loaded.size
    if width < 32 or height < 32 or x < 0 or y < 0 or x + width > image_width or y + height > image_height:
        raise ValueError("Crop must be at least 32 × 32 pixels and stay inside the image.")
    crop = loaded.rgb.crop((x, y, x + width, y + height))
    out = io.BytesIO()
    crop.save(out, format="PNG", optimize=False)
    return out.getvalue()

def inspect_bytes(data: bytes, filename: str, *, verify=False):
    settings = _settings()
    with admit(settings.max_concurrency), measure("perception"):
        result = InspectionEngine(settings).inspect_sync(
            data, InspectionOptions(name=Path(filename).name, verify=verify, annotate=True)
        )
    annotated = None
    if result.annotated_bgr is not None:
        ok, buffer = cv2.imencode(".jpg", result.annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("Could not encode the generated annotation.")
        annotated = buffer.tobytes()
    return result.perception.model_dump(mode="json"), annotated

def inspect_hierarchical_bytes(data: bytes, filename: str, *, annotate=True):
    """One primary completion for the entire crop, retaining the full device array."""
    settings = _settings()
    with admit(settings.max_concurrency), measure("perception"):
        result = AdvancedInspectionEngine(settings).inspect_sync(
            data, AdvancedInspectionOptions(name=Path(filename).name, annotate=annotate))
    annotated = None
    if result.annotated_bgr is not None:
        ok, buffer = cv2.imencode(".jpg", result.annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("Could not encode the generated annotation.")
        annotated = buffer.tobytes()
    return result.perception.model_dump(mode="json"), annotated


def inspect_reference_hierarchical_bytes(data: bytes, filename: str):
    """Save reference inference before generating its canonical annotation."""
    return inspect_hierarchical_bytes(data, filename, annotate=False)


def adaptive_configured():
    from django.conf import settings
    return bool(getattr(settings, "PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG", None))


def inspect_adaptive_bytes(data: bytes, filename: str, spatial_config=None, *, annotate=True):
    """Opt-in Phase 3 inference with one primary run and bounded targeted verification."""
    from django.conf import settings as django_settings
    from adaptive_verification import AdaptiveConfig, AdaptiveInspectionEngine
    config = AdaptiveConfig.model_validate_json(Path(django_settings.PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG).read_bytes())
    settings = _settings()
    with admit(settings.max_concurrency), measure("perception"):
        result = AdaptiveInspectionEngine(settings, config=config, spatial_config=spatial_config).inspect_sync(
            data, AdvancedInspectionOptions(name=Path(filename).name, annotate=annotate))
    annotated = None
    if result.primary.annotated_bgr is not None:
        ok, buffer = cv2.imencode(".jpg", result.primary.annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("Could not encode the generated annotation.")
        annotated = buffer.tobytes()
    verification = result.verification.model_dump(mode="json") if result.verification else None
    return result.primary.perception.model_dump(mode="json"), annotated, verification


def inspect_reference_adaptive_bytes(data: bytes, filename: str):
    return inspect_adaptive_bytes(data, filename, annotate=False)


def inspect_bound_hierarchical_bytes(data, filename, reference_metadata):
    perception, overlay = inspect_hierarchical_bytes(data, filename)
    return perception, overlay, verify_bound_hierarchical(data, perception, reference_metadata)

def _confusable_ocr_targets(primary, spatial, reference_metadata):
    """Find confusable readings only after reliable geometric correspondence."""
    from django.conf import settings as django_settings
    from hierarchical_comparison.alignment import estimate_alignment
    from hierarchical_comparison.config import load_config
    from hierarchical_comparison.correspondence import match_devices
    from hierarchical_comparison.engine import _geoms
    from hierarchical_comparison.text import compare
    from inspection_engine.v2_schemas import PerceptionV2
    from spatial_engine import (load_spatial_evidence, load_terminal_slot_model, localize_inspection,
                                verify_spatial_source)

    phase = reference_metadata.get("phase4") or {}
    if not all(phase.get(k) for k in ("spatial", "slot_model", "spatial_config")):
        return {}
    reference = PerceptionV2.model_validate(reference_metadata["perception"])
    ref_spatial = load_spatial_evidence(phase["spatial"])
    if not verify_spatial_source(ref_spatial, reference):
        original = PerceptionV2.model_validate(reference_metadata["original_perception"])
        if not verify_spatial_source(ref_spatial, original):
            raise ValueError("Reference spatial evidence is inconsistent.")
    model = load_terminal_slot_model(phase["slot_model"])
    cfg = load_config(getattr(django_settings, "PANELSIGHT_HIERARCHICAL_COMPARISON_CONFIG", None))
    by_obs = {d.reference_device_obs_id: d for d in model.devices}
    refs = _geoms(reference, {f.device_obs_id: f for f in ref_spatial.frames}, by_obs, "reference")
    obs = _geoms(primary, {f.device_obs_id: f for f in spatial.frames}, None, "inspection")
    refs, obs = [g for g in refs if g.has_box], [g for g in obs if g.has_box]
    transform, alignment = estimate_alignment(refs, obs, cfg.alignment)
    pairs = match_devices(refs, obs, transform, alignment, cfg.correspondence)
    rd = {d.obs_id: d for d in reference.devices}
    od = {d.obs_id: d for d in primary.devices}
    frames = {f.device_obs_id: f for f in spatial.frames}
    mapping, targets = {}, {}
    for pair in pairs:
        if not (pair.status == "matched" and pair.reliable and pair.ref and pair.insp
                and pair.ref.obs_id in rd and pair.insp.obs_id in od):
            continue
        r, o = rd[pair.ref.obs_id], od[pair.insp.obs_id]
        if (r.device_id.status == o.device_id.status == "ok" and o.device_id.box_px
                and compare(r.device_id.text, o.device_id.text) == "confusable"):
            targets[o.device_id.obs_id] = ("device_label",)
        frame, device = frames.get(o.obs_id), by_obs.get(r.obs_id)
        if (frame and frame.eligibility == "eligible" and device and
                device.device_type == frame.device_type):
            mapping[device.reference_device_key] = o.obs_id
    if mapping:
        localized = localize_inspection(model, spatial, mapping, expected_reference=model.reference,
                                        config=phase["spatial_config"])
        slots = {s.slot_id: s for d in model.devices for s in d.slots()}
        ref_obs = {o.obs_id: o for o in reference.observations()}
        insp_obs = {o.obs_id: o for o in primary.observations()}
        for loc in localized.localizations:
            slot = slots.get(loc.selected_slot_id)
            o = insp_obs.get(loc.obs_id)
            if loc.status != "localized" or not slot or len(slot.expected_ferrule_obs_ids) != 1 or not o:
                continue
            r = ref_obs.get(slot.expected_ferrule_obs_ids[0])
            if r and r.status == o.status == "ok" and compare(r.text, o.text) == "confusable":
                targets[o.obs_id] = ("ferrule_ocr",)
    return targets


def verify_bound_hierarchical(data, perception, reference_metadata):
    """Recover unresolved OCR from the primary crop with a bounded request budget."""
    from inspection_engine.v2_schemas import PerceptionV2
    primary = PerceptionV2.model_validate(perception)
    if primary.status.value == "ERROR":
        return None
    settings = _settings()
    if not settings.has_api_key():
        return None
    from adaptive_verification import AdaptiveConfig, verify_existing
    from inspection_engine.abby_client import AbbyClient
    from spatial_engine import analyze_spatial
    from django.conf import settings as django_settings
    config_path = getattr(django_settings, "PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG", None)
    config = AdaptiveConfig.model_validate_json(Path(config_path).read_bytes()) if config_path else AdaptiveConfig(enabled=True)
    if not config.enabled:
        return None
    spatial_config = (reference_metadata.get("phase4") or {}).get("spatial_config")
    spatial = analyze_spatial(primary, spatial_config, image=data)
    targets = _confusable_ocr_targets(primary, spatial, reference_metadata)
    unresolved = any(o.status != "occluded" and (o.status in ("unreadable", "ambiguous") or not o.text)
                     and o.box_px for o in primary.observations())
    if not targets and not unresolved:
        return None

    async def recover():
        client = AbbyClient(settings)
        try:
            await client.open()
            return await verify_existing(primary, spatial, data, config, client=client,
                deadline=time.monotonic() + settings.total_deadline_s, secrets=settings.secrets(),
                required_tasks=targets)
        finally:
            await client.aclose()

    try:
        with admit(settings.max_concurrency), measure("targeted_ocr"):
            evidence = asyncio.run(recover())
        return evidence.model_dump(mode="json")
    except Exception as exc:
        log.warning("Targeted OCR verification failed (%s)", type(exc).__name__)
        return None


def regenerate_overlay(crop_path: Path, metadata: dict) -> bytes:
    if is_hierarchical(metadata):
        from inspection_engine.v2_schemas import PerceptionV2
        from spatial_engine.images import load_bound_image
        perception = PerceptionV2.model_validate(metadata)
        if not perception.image:
            raise ValueError("Perception has no bound image.")
        rgb = load_bound_image(crop_path, perception.image)
        annotated = annotate_v2(rgb, perception)
    else:
        perception = PerceptionResult.model_validate(metadata)
        with Image.open(crop_path) as im:
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
        annotated = annotate(rgb, perception)
    ok, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 94])
    if not ok:
        raise ValueError("Could not regenerate annotation.")
    return buf.tobytes()
