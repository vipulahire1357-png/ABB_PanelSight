"""Adapter to the existing Phase 1 inspection engine."""
import io
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from inspection_engine import (AdvancedInspectionEngine, AdvancedInspectionOptions, InspectionEngine,
                               InspectionOptions, load_settings)
from inspection_engine.annotation import annotate, annotate_v2
from inspection_engine.image_processing import load_image
from inspection_engine.schemas import PerceptionResult
from .admission import admit
from ..observability import measure
from .hierarchy import is_hierarchical

def _settings():
    return load_settings()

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

def inspect_bytes(data: bytes, filename: str):
    settings = _settings()
    with admit(settings.max_concurrency), measure("perception"):
        result = InspectionEngine(settings).inspect_sync(
            data, InspectionOptions(name=Path(filename).name, verify=False, annotate=True)
        )
    annotated = None
    if result.annotated_bgr is not None:
        ok, buffer = cv2.imencode(".jpg", result.annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("Could not encode the generated annotation.")
        annotated = buffer.tobytes()
    return result.perception.model_dump(mode="json"), annotated

def inspect_hierarchical_bytes(data: bytes, filename: str):
    """One primary completion for the entire crop, retaining the full device array."""
    settings = _settings()
    with admit(settings.max_concurrency), measure("perception"):
        result = AdvancedInspectionEngine(settings).inspect_sync(
            data, AdvancedInspectionOptions(name=Path(filename).name, annotate=True))
    annotated = None
    if result.annotated_bgr is not None:
        ok, buffer = cv2.imencode(".jpg", result.annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("Could not encode the generated annotation.")
        annotated = buffer.tobytes()
    return result.perception.model_dump(mode="json"), annotated


def adaptive_configured():
    from django.conf import settings
    return bool(getattr(settings, "PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG", None))


def inspect_adaptive_bytes(data: bytes, filename: str, spatial_config=None):
    """Opt-in Phase 3 inference with one primary run and bounded targeted verification."""
    from django.conf import settings as django_settings
    from adaptive_verification import AdaptiveConfig, AdaptiveInspectionEngine
    config = AdaptiveConfig.model_validate_json(Path(django_settings.PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG).read_bytes())
    settings = _settings()
    with admit(settings.max_concurrency), measure("perception"):
        result = AdaptiveInspectionEngine(settings, config=config, spatial_config=spatial_config).inspect_sync(
            data, AdvancedInspectionOptions(name=Path(filename).name, annotate=True))
    annotated = None
    if result.primary.annotated_bgr is not None:
        ok, buffer = cv2.imencode(".jpg", result.primary.annotated_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("Could not encode the generated annotation.")
        annotated = buffer.tobytes()
    verification = result.verification.model_dump(mode="json") if result.verification else None
    return result.primary.perception.model_dump(mode="json"), annotated, verification


def inspect_bound_hierarchical_bytes(data, filename, reference_metadata):
    if adaptive_configured():
        return inspect_adaptive_bytes(data, filename, (reference_metadata.get("phase4") or {}).get("spatial_config"))
    perception, overlay = inspect_hierarchical_bytes(data, filename)
    return perception, overlay, None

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
