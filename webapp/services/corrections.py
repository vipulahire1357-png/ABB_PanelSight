"""Field allow-list for Phase 3 OCR-only edits."""
from __future__ import annotations
from django.utils import timezone
from inspection_engine import load_settings
from inspection_engine.redaction import redact
from inspection_engine.schemas import PerceptionResult
from .perception import regenerate_overlay
from .storage import draft_path, write_bytes
from .hierarchy import edit_hierarchy, is_hierarchical

def apply_inspection_label_edits(draft, edits: dict, expected_revision: int, associate: str):
    """Apply text-only corrections to stored metadata and regenerate its overlay locally."""
    if expected_revision != draft.revision:
        raise ValueError("This inspection draft changed. Reload it before editing.")
    if is_hierarchical(draft.perception):
        metadata, corrections = edit_hierarchy(draft.perception, edits, corrections=draft.corrections,
            actor=associate, revision=expected_revision, text_only=True, timestamp=timezone.now().isoformat())
        return metadata, corrections, regenerate_overlay(draft_path(draft.crop_image_path), metadata)
    result = PerceptionResult.model_validate(draft.perception)
    allowed = {}
    if result.device_id is not None:
        allowed[result.device_id.obs_id] = (result.device_id, "text")
    for observation in [*result.upper, *result.lower, *result.unassigned]:
        allowed[observation.obs_id] = (observation, "text")
    if not isinstance(edits, dict):
        raise ValueError("Corrections must be an object keyed by observation ID.")
    corrections = list(draft.corrections)
    for obs_id, field_value in edits.items():
        if obs_id not in allowed or not isinstance(field_value, str) or len(field_value) > 200:
            raise ValueError("Unknown observation ID or invalid label.")
        if any(ord(char) < 32 or ord(char) == 127 for char in field_value):
            raise ValueError("Labels cannot contain control characters.")
        field_value = redact(field_value, load_settings().secrets())
        target, field = allowed[obs_id]
        if target is None:
            raise ValueError("The requested observation does not exist.")
        old = getattr(target, field)
        if old == field_value:
            continue
        ai_value = (draft.original_perception.get("device_id", {}).get("text") if obs_id == "DEVICE_ID" else
                     next((item.get("text") for item in
                           draft.original_perception.get("upper", []) + draft.original_perception.get("lower", []) +
                           draft.original_perception.get("unassigned", [])
                           if item.get("obs_id") == obs_id), None))
        corrections.append({
            "obs_id": obs_id, "field": field, "original_ai_value": ai_value,
            "previous_reviewed_value": old, "new_reviewed_value": field_value,
            "associate_name": associate, "timestamp": timezone.now().isoformat(),
            "revision": expected_revision + 1, "source": "manual_correction",
        })
        setattr(target, field, field_value)
    metadata = result.model_dump(mode="json")
    overlay = regenerate_overlay(draft_path(draft.crop_image_path), metadata)
    return metadata, corrections, overlay

def persist_inspection_corrections(draft, expected_revision: int, metadata: dict, corrections: list, overlay: bytes):
    """Persist corrections after revision reservation; the caller owns the transaction/CAS."""
    revision = expected_revision + 1
    annotation_path = draft_path(draft.crop_image_path).parent / f"annotated-r{revision}.jpg"
    write_bytes(annotation_path, overlay)
    try:
        draft.perception = metadata
        draft.corrections = corrections
        draft.revision = revision
        draft.save(update_fields=["perception", "corrections", "revision", "updated_at"])
    except Exception:
        annotation_path.unlink(missing_ok=True)
        raise
    return annotation_path
