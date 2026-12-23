"""Persistent panel preparation, perception queue and panel-level publication."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import json
import logging
from pathlib import Path
import shutil
import threading
import time
import uuid

from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from inspection_engine import load_settings
from inspection_engine.redaction import redact
from inspection_engine.schemas import ProcessingStatus
from ..models import GenerationDraft, Inspection, InspectionDraft, PanelInspectionBatch
from .phase5 import compare_and_verify_safely
from .inspections import get_reference_binding, publish_inspection, run_hierarchical_inspection, run_inspection
from .hierarchy import is_hierarchical, parse_perception, structural_errors, validate_reviewed
from .perception import crop_png, decode_upload
from .storage import draft_dir, draft_file, write_bytes

log = logging.getLogger(__name__)
S = InspectionDraft.State
B = PanelInspectionBatch.State
_lock = threading.Lock()
_executor = None
_running = set()
_comparison_executor = None
_comparing = set()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def clean_label(value, label):
    if not isinstance(value, str):
        raise ValueError(f"{label} is required.")
    value = value.strip()
    if not value or len(value) > 120 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f"{label} must contain 1–120 characters without control characters.")
    return value


def pending(session_key, project, panel_id, user):
    return InspectionDraft.objects.filter(
        session_key=session_key, project=project, panel_id=panel_id,
        panel_preparation=True, batch__isnull=True, state=S.UPLOADED, created_by=user,
    ).select_related("golden_reference", "project").order_by("created_at")


def remove_draft_files(draft):
    try:
        source = draft_file(draft, draft.source_image_path)
        crop = draft_file(draft, draft.crop_image_path)
        if source.parent == crop.parent:
            shutil.rmtree(source.parent, ignore_errors=True)
    except (ValueError, OSError):
        pass


def prepare_device(*, session_key, user, project, panel_id, inspector, reference_id,
                   request_key, upload, crop_box, replace_id=None):
    panel_id = clean_label(panel_id, "Panel ID")
    inspector = clean_label(inspector, "Inspector Name")
    binding = get_reference_binding(project.id, reference_id)
    if upload is None:
        raise ValueError("Upload or capture an image first.")
    source = upload.read()
    loaded = decode_upload(source, Path(upload.name).name)
    extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(loaded.source_format)
    if not extension:
        raise ValueError("Only JPG, JPEG, PNG and WEBP images are supported.")
    crop = crop_png(loaded, crop_box)
    source_hash, crop_hash = digest(source), digest(crop)
    existing = InspectionDraft.objects.filter(generation_key=request_key, session_key=session_key, created_by=user,
                                               panel_preparation=True).first()
    if existing:
        if (existing.project_id != project.id or existing.panel_id != panel_id or
                existing.associate_name != inspector or existing.golden_reference_id != binding.reference.id or
                existing.source_sha256 != source_hash or existing.crop_sha256 != crop_hash):
            raise ValueError("This request key is bound to a different image or panel.")
        return existing
    draft_id = uuid.uuid4()
    folder = draft_dir(session_key, str(draft_id))
    source_path, crop_path = folder / ("source" + extension), folder / "crop.png"
    try:
        write_bytes(source_path, source)
        write_bytes(crop_path, crop)
        from django.conf import settings
        with transaction.atomic():
            # Acquire the SQLite writer lock before checking the collection.
            InspectionDraft.objects.filter(session_key=session_key, created_by=user, panel_preparation=True,
                state=S.UPLOADED).update(revision=F("revision"))
            other = InspectionDraft.objects.filter(session_key=session_key, created_by=user,
                panel_preparation=True, batch__isnull=True, state=S.UPLOADED)
            if other.exclude(project=project, panel_id=panel_id, associate_name=inspector).exists():
                raise ValueError("Finish or remove the pending images before changing panel details.")
            # Serialize changes to the pending collection before checking its contents.
            if replace_id:
                changed = InspectionDraft.objects.filter(
                    id=replace_id, session_key=session_key, created_by=user, project=project, panel_id=panel_id,
                    associate_name=inspector, golden_reference=binding.reference,
                    panel_preparation=True, batch__isnull=True, state=S.UPLOADED,
                ).update(state=S.DISCARDED, revision=F("revision") + 1)
                if not changed:
                    raise ValueError("The pending image changed. Refresh the panel before replacing it.")
                previous = InspectionDraft.objects.get(pk=replace_id)
                transaction.on_commit(lambda: remove_draft_files(previous))
            collection = pending(session_key, project, panel_id, user)
            if collection.exclude(associate_name=inspector).exists():
                raise ValueError("This panel has pending images for a different inspector.")
            if collection.filter(golden_reference=binding.reference).exists():
                raise ValueError("This device is already pending. Use Replace to change its image.")
            draft = InspectionDraft.objects.create(
                id=draft_id, generation_key=request_key, session_key=session_key, created_by=user,
                project=project, golden_reference=binding.reference, panel_id=panel_id, associate_name=inspector,
                panel_preparation=True, state=S.UPLOADED, crop_box=crop_box,
                source_image_path=source_path.relative_to(settings.MEDIA_ROOT).as_posix(),
                crop_image_path=crop_path.relative_to(settings.MEDIA_ROOT).as_posix(),
                source_sha256=source_hash, crop_sha256=crop_hash,
                reference_metadata_sha256=binding.metadata_sha256, reference_image_sha256=binding.image_sha256,
                reference_version=binding.version,
            )
        return draft
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def remove_pending(draft):
    changed = InspectionDraft.objects.filter(
        id=draft.id, session_key=draft.session_key, panel_preparation=True,
        batch__isnull=True, state=S.UPLOADED, revision=draft.revision,
    ).update(state=S.DISCARDED, revision=F("revision") + 1)
    if not changed:
        raise ValueError("The pending image changed. Refresh the panel.")
    transaction.on_commit(lambda: remove_draft_files(draft))


def _binding(draft):
    binding = get_reference_binding(draft.project_id, draft.golden_reference_id)
    if (binding.metadata_sha256 != draft.reference_metadata_sha256 or
            binding.image_sha256 != draft.reference_image_sha256 or binding.version != draft.reference_version):
        raise ValueError("The Golden Reference changed after the image was prepared.")
    return binding


def _image_bytes(draft):
    source = draft_file(draft, draft.source_image_path).read_bytes()
    crop = draft_file(draft, draft.crop_image_path).read_bytes()
    if digest(source) != draft.source_sha256 or digest(crop) != draft.crop_sha256:
        raise ValueError("The prepared image failed its integrity check.")
    return crop


def usable(draft):
    """Check evidence and perception without requiring a manual review."""
    binding = _binding(draft)
    _image_bytes(draft)
    if is_hierarchical(binding.metadata.get("perception")) and not is_hierarchical(draft.perception):
        raise ValueError("Inspection perception does not match the reference schema.")
    original = parse_perception(draft.original_perception)
    reviewed = parse_perception(draft.perception)
    if is_hierarchical(draft.perception):
        validate_reviewed(draft.original_perception, draft.perception, draft.corrections)
    if original.status == ProcessingStatus.ERROR or reviewed.status == ProcessingStatus.ERROR:
        error = getattr(reviewed, "error", None)
        if error and error.code == "recapture_required":
            raise ValueError(error.message)
        quality = next((i.message for i in reviewed.issues if i.message.startswith("Image is ")), None)
        if quality:
            raise ValueError(quality)
        raise ValueError("Perception failed. Retry this device.")
    if (not original.image or not reviewed.image or original.inspection_id != reviewed.inspection_id or
            original.image.sha256 != draft.crop_sha256 or reviewed.image.sha256 != draft.crop_sha256 or
            (original.image.original_width, original.image.original_height) !=
            (reviewed.image.original_width, reviewed.image.original_height)):
        raise ValueError("Perception is not bound to the prepared crop.")
    if is_hierarchical(draft.perception):
        errors = structural_errors(reviewed)
        if errors:
            raise ValueError(" ".join(errors) + " Retry this device.")
        return reviewed
    device = reviewed.device
    w, h = reviewed.image.original_width, reviewed.image.original_height
    if (not device or not device.box_valid or not device.box_px or len(device.box_px) != 4 or
            not (0 <= device.box_px[0] < device.box_px[2] <= w and
                 0 <= device.box_px[1] < device.box_px[3] <= h)):
        raise ValueError("The target device has no usable bounding box. Retry this device.")
    if any(issue.severity == "error" for issue in reviewed.issues):
        raise ValueError("Perception contains blocking errors. Retry this device.")
    return reviewed


def start_batch(*, session_key, user, project, panel_id, inspector, request_key, draft_ids):
    panel_id = clean_label(panel_id, "Panel ID")
    inspector = clean_label(inspector, "Inspector Name")
    if not isinstance(draft_ids, list) or not draft_ids or len(set(draft_ids)) != len(draft_ids):
        raise ValueError("Select at least one distinct pending device.")
    existing = PanelInspectionBatch.objects.filter(request_key=request_key, session_key=session_key, created_by=user).first()
    if existing:
        if (existing.project_id != project.id or existing.panel_id != panel_id or
                existing.inspector_name != inspector or
                set(map(str, existing.devices.values_list("id", flat=True))) != set(draft_ids)):
            raise ValueError("This panel request key is bound to different devices.")
        return existing
    try:
        with transaction.atomic():
            batch = PanelInspectionBatch.objects.create(
                request_key=request_key, session_key=session_key, created_by=user,
                project=project, panel_id=panel_id, inspector_name=inspector,
            )
            collection = pending(session_key, project, panel_id, user)
            devices = list(collection)
            if set(str(d.id) for d in devices) != set(draft_ids) or any(d.associate_name != inspector for d in devices):
                raise ValueError("The pending collection changed. Refresh before starting the panel.")
            for draft in devices:
                _binding(draft)
                _image_bytes(draft)
            count = collection.filter(id__in=draft_ids).update(batch=batch, state=S.QUEUED)
            if count != len(devices):
                raise ValueError("The pending collection changed. Refresh before starting the panel.")
    except IntegrityError:
        existing = PanelInspectionBatch.objects.filter(request_key=request_key, session_key=session_key, created_by=user).first()
        if existing and existing.project_id == project.id and existing.panel_id == panel_id and existing.inspector_name == inspector:
            if set(map(str, existing.devices.values_list("id", flat=True))) == set(draft_ids):
                return existing
        raise ValueError("This panel request was already used.") from None
    return batch


def refresh_state(batch_id):
    batch = PanelInspectionBatch.objects.get(pk=batch_id)
    if batch.state in {B.SUBMITTING, B.SUBMITTED}:
        return batch.state
    states = set(batch.devices.values_list("state", flat=True))
    state = (B.PROCESSING if S.PROCESSING in states else B.QUEUED if S.QUEUED in states else
             B.ERROR if S.ERROR in states else B.READY if states == {S.READY} else B.ERROR)
    PanelInspectionBatch.objects.filter(pk=batch_id).exclude(state__in=[B.SUBMITTING, B.SUBMITTED]).update(state=state)
    return state


def process_device(draft_id):
    """Claim one durable job. An expired lease makes interrupted work recoverable."""
    token = uuid.uuid4()
    now = timezone.now()
    settings = load_settings()
    lease = timedelta(seconds=max(120, settings.total_deadline_s + 90))
    claimable = Q(state=S.QUEUED) | Q(state=S.PROCESSING, claim_until__lt=now)
    with transaction.atomic():
        changed = InspectionDraft.objects.filter(pk=draft_id, panel_preparation=True, batch__isnull=False).filter(
            claimable).update(state=S.PROCESSING, claim_token=token, claim_until=now + lease)
        if changed:
            # The initial write serializes claims on the application's SQLite database.
            active = (InspectionDraft.objects.filter(panel_preparation=True, state=S.PROCESSING,
                                                     claim_until__gte=now).count() +
                      GenerationDraft.objects.filter(reference_group__isnull=False, state="processing",
                                                     claim_until__gte=now).count())
            if active > settings.max_concurrency:
                InspectionDraft.objects.filter(pk=draft_id, claim_token=token).update(
                    state=S.QUEUED, claim_token=None, claim_until=None)
                changed = 0
    if not changed:
        return
    draft = InspectionDraft.objects.select_related("golden_reference", "project").get(pk=draft_id)
    refresh_state(draft.batch_id)
    try:
        binding = _binding(draft)
        crop = _image_bytes(draft)
        inspect = run_hierarchical_inspection if is_hierarchical(binding.metadata.get("perception")) else run_inspection
        from .perception import adaptive_configured, inspect_bound_hierarchical_bytes, verify_bound_hierarchical
        verification = None
        if adaptive_configured() and is_hierarchical(binding.metadata.get("perception")):
            metadata, _, verification = inspect_bound_hierarchical_bytes(crop, "inspection.png", binding.metadata)
        else:
            metadata, _ = inspect(crop, "inspection.png")
            if is_hierarchical(binding.metadata.get("perception")):
                verification = verify_bound_hierarchical(crop, metadata, binding.metadata)
        metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), load_settings().secrets()))
        metadata = parse_perception(metadata).model_dump(mode="json")
        if metadata.get("device"):
            metadata["device"]["name"] = draft.golden_reference.registered_name
        draft.original_perception = metadata
        draft.verification = verification
        draft.perception = json.loads(json.dumps(metadata))
        draft.corrections = []
        draft.state = S.READY
        usable(draft)
        error = ""
    except Exception as exc:
        log.warning("Panel perception failed for draft %s (%s)", draft_id, type(exc).__name__)
        draft.state = S.ERROR
        error = ("Perception failed. Retry this device." if not isinstance(exc, ValueError)
                 else str(exc)[:500])
    values = {"state": draft.state, "last_error": error, "claim_token": None, "claim_until": None}
    if draft.original_perception:
        values.update(original_perception=draft.original_perception, perception=draft.perception,
                      corrections=draft.corrections, verification=draft.verification)
    InspectionDraft.objects.filter(pk=draft_id, claim_token=token, state=S.PROCESSING).update(**values)
    refresh_state(draft.batch_id)


def retry_device(draft):
    if not draft.batch_id:
        raise ValueError("This device is not part of a panel.")
    _binding(draft)
    _image_bytes(draft)
    with transaction.atomic():
        changed = InspectionDraft.objects.filter(pk=draft.id, state=S.ERROR, revision=draft.revision,
            batch__state__in=[B.ERROR, B.READY, B.PROCESSING, B.QUEUED]).update(
                state=S.QUEUED, revision=F("revision") + 1, last_error="")
        if not changed:
            raise ValueError("Only a failed device can be retried.")
        if draft.original_perception:
            history = [*draft.processing_history, {"revision": draft.revision,
                "original_perception": draft.original_perception, "perception": draft.perception, "verification": draft.verification,
                "corrections": draft.corrections, "recorded_at": timezone.now().isoformat()}]
            InspectionDraft.objects.filter(pk=draft.id).update(processing_history=history)
    refresh_state(draft.batch_id)


def submit_batch(batch):
    """Publish every device atomically; persisted comparisons can then be dispatched."""
    batch.refresh_from_db()
    if batch.state == B.SUBMITTED:
        return list(batch.inspections.order_by("source_draft__created_at", "id"))
    if batch.state == B.READY:
        failures = []
        for draft in batch.devices.select_related("golden_reference", "project"):
            try:
                usable(draft)
            except (ValueError, OSError) as exc:
                reason = (str(exc) if isinstance(exc, ValueError) else
                          "Stored image evidence is missing or unreadable.")
                changed = InspectionDraft.objects.filter(pk=draft.id, state=S.READY, revision=draft.revision).update(
                    state=S.ERROR, last_error=reason[:500], revision=F("revision") + 1)
                if changed:
                    failures.append(draft.golden_reference.registered_name)
        if failures:
            refresh_state(batch.id)
            raise ValueError("Check and retry these devices before submission. " + ", ".join(failures))
    files = []
    try:
        with transaction.atomic():
            claimed = PanelInspectionBatch.objects.filter(pk=batch.id, state=B.READY).update(state=B.SUBMITTING)
            if not claimed:
                batch.refresh_from_db()
                if batch.state == B.SUBMITTED:
                    return list(batch.inspections.order_by("source_draft__created_at", "id"))
                raise ValueError("The panel is not ready or is already being submitted.")
            batch.state = B.SUBMITTING
            devices = list(batch.devices.select_related("golden_reference", "project").order_by("created_at"))
            if not devices or any(d.state != S.READY or d.project_id != batch.project_id or
                                  d.panel_id != batch.panel_id or d.associate_name != batch.inspector_name or
                                  d.golden_reference.project_id != batch.project_id for d in devices):
                raise ValueError("The complete panel must contain ready, matching device evidence.")
            for draft in devices:
                usable(draft)
            records = [publish_inspection(draft, expected_revision=draft.revision, panel_batch=batch,
                                          publication_files=files) for draft in devices]
            PanelInspectionBatch.objects.filter(pk=batch.id).update(state=B.SUBMITTED, updated_at=timezone.now())
    except Exception:
        for path in files:
            path.unlink(missing_ok=True)
        raise
    return records


def _run_job(draft_id):
    close_old_connections()
    try:
        process_device(draft_id)
    except Exception:
        log.exception("Panel queue job failed for %s", draft_id)
    finally:
        close_old_connections()
        with _lock:
            _running.discard(str(draft_id))


def dispatch(batch_id=None):
    """Start bounded workers for durable jobs. Polling or the worker command resumes them."""
    global _executor
    now = timezone.now()
    # A worker can stop after saving the last device and before updating its batch.
    stale = PanelInspectionBatch.objects.filter(state__in=[B.QUEUED, B.PROCESSING]).exclude(
        devices__state__in=[S.QUEUED, S.PROCESSING])
    if batch_id:
        stale = stale.filter(pk=batch_id)
    for stale_id in stale.values_list("id", flat=True):
        refresh_state(stale_id)
    query = InspectionDraft.objects.filter(panel_preparation=True, batch__isnull=False).filter(
        Q(state=S.QUEUED) | Q(state=S.PROCESSING, claim_until__lt=now))
    if batch_id:
        query = query.filter(batch_id=batch_id)
    ids = list(query.order_by("created_at").values_list("id", flat=True))
    if not ids:
        return
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=load_settings().max_concurrency, thread_name_prefix="panel")
        for draft_id in ids:
            if str(draft_id) not in _running:
                _running.add(str(draft_id))
                _executor.submit(_run_job, draft_id)


def wait_for_workers():
    while True:
        with _lock:
            if not _running and not _comparing:
                return
        time.sleep(0.1)


def resume_comparisons(batch_id=None):
    """Dispatch persisted comparisons without blocking the request thread."""
    global _comparison_executor
    query = Inspection.objects.filter(panel_batch__state=B.SUBMITTED, comparison_status=Inspection.ComparisonStatus.PENDING).filter(
        Q(comparison_claim_until__isnull=True) | Q(comparison_claim_until__lt=timezone.now()))
    if batch_id:
        query = query.filter(panel_batch_id=batch_id)
    ids = list(query.order_by("submitted_at", "id").values_list("id", flat=True)[:100])
    if not ids:
        return
    with _lock:
        if _comparison_executor is None:
            _comparison_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="panel-compare")
        for inspection_id in ids:
            key = str(inspection_id)
            if key not in _comparing:
                _comparing.add(key)
                _comparison_executor.submit(_compare_job, inspection_id)


def _compare_job(inspection_id):
    close_old_connections()
    try:
        compare_and_verify_safely(inspection_id)
    finally:
        close_old_connections()
        with _lock:
            _comparing.discard(str(inspection_id))
