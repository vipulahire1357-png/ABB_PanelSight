"""Vertical reference preparation and durable per-device processing."""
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

from django.conf import settings
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from inspection_engine import load_settings
from inspection_engine.redaction import redact
from ..models import GenerationDraft, InspectionDraft, ReferenceGroup
from .hierarchy import is_hierarchical, parse_perception, structural_errors
from .panels import clean_label
from .perception import (adaptive_configured, crop_png, decode_upload, inspect_adaptive_bytes,
                         inspect_hierarchical_bytes, regenerate_overlay)
from .storage import draft_dir, draft_file, write_bytes

log = logging.getLogger(__name__)
_lock = threading.Lock()
_executor = None
_running = set()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def create_group(*, project, panel_id, vertical_id, admin_name, description, request_key, user, session_key):
    panel_id = clean_label(panel_id, "Panel ID")
    vertical_id = clean_label(vertical_id, "Vertical ID")
    admin_name = clean_label(admin_name, "Admin Name")
    if project.is_archived:
        raise ValueError("Select an active project.")
    def matches(group):
        return (group.created_by_id == user.pk and group.session_key == session_key and
                group.project_id == project.pk and group.panel_id == panel_id and
                group.vertical_id == vertical_id and group.admin_name == admin_name and
                group.description == description)
    existing = ReferenceGroup.objects.filter(request_key=request_key).first()
    if existing:
        if matches(existing):
            return existing
        raise ValueError("This request key is already in use.")
    try:
        with transaction.atomic():
            return ReferenceGroup.objects.create(project=project, panel_id=panel_id, vertical_id=vertical_id,
                admin_name=admin_name, description=description, request_key=request_key,
                created_by=user, session_key=session_key)
    except IntegrityError:
        existing = ReferenceGroup.objects.filter(request_key=request_key).first()
        if existing and matches(existing):
            return existing
        raise ValueError("This project already has a reference group for that Vertical ID.") from None


def image_bytes(draft):
    source = draft_file(draft, draft.source_image_path).read_bytes()
    crop = draft_file(draft, draft.crop_image_path).read_bytes()
    if digest(source) != draft.source_sha256 or digest(crop) != draft.crop_sha256:
        raise ValueError("The prepared image failed its integrity check.")
    return crop


def _remove_files(draft):
    try:
        source = draft_file(draft, draft.source_image_path)
        crop = draft_file(draft, draft.crop_image_path)
        if source.parent == crop.parent:
            shutil.rmtree(source.parent, ignore_errors=True)
    except (ValueError, OSError):
        pass


def _lock_group(group):
    # Acquire the SQLite writer lock before checking mutable membership.
    ReferenceGroup.objects.filter(pk=group.pk).update(updated_at=timezone.now())
    return ReferenceGroup.objects.get(pk=group.pk)


def _editable(group):
    if group.state != ReferenceGroup.State.PREPARING or group.frozen_at:
        raise ValueError("This group has been frozen for generation.")
    if group.project.is_archived:
        raise ValueError("This project is archived.")


def _owned(group, user, session_key):
    if group.created_by_id != user.pk or group.session_key != session_key:
        raise ValueError("This group belongs to another session.")


def prepare_device(*, group, user, session_key, device_name, request_key, upload, crop_box, replace_id=None):
    device_name = clean_label(device_name, "Device Name")
    if upload is None:
        raise ValueError("Upload or capture an image first.")
    source = upload.read()
    loaded = decode_upload(source, Path(upload.name).name)
    extension = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(loaded.source_format)
    if not extension:
        raise ValueError("Only JPG, JPEG, PNG and WEBP images are supported.")
    crop = crop_png(loaded, crop_box)
    source_hash, crop_hash = digest(source), digest(crop)
    def matches(d):
        return (d.reference_group_id == group.pk and d.created_by_id == user.pk and
                d.device_class == device_name and d.source_sha256 == source_hash and d.crop_sha256 == crop_hash)
    existing = GenerationDraft.objects.filter(generation_key=request_key).first()
    if existing:
        if matches(existing):
            return existing
        raise ValueError("This request key is already bound to another image.")
    draft_id = uuid.uuid4()
    folder = draft_dir(session_key, str(draft_id))
    src, cropped = folder / ("source" + extension), folder / "crop.png"
    try:
        write_bytes(src, source)
        write_bytes(cropped, crop)
        with transaction.atomic():
            current = _lock_group(group)
            _editable(current)
            if current.created_by_id != user.pk or current.session_key != session_key:
                raise ValueError("This group belongs to another session.")
            previous = None
            if replace_id:
                previous = current.devices.filter(pk=replace_id, state="prepared").first()
                if not previous or previous.device_key != device_name.casefold():
                    raise ValueError("Select the matching prepared device to replace.")
            duplicates = current.devices.filter(device_key=device_name.casefold())
            if previous:
                duplicates = duplicates.exclude(pk=previous.pk)
            if duplicates.exists():
                raise ValueError("This Device Name is already prepared. Use Replace.")
            if previous:
                previous.delete()
            draft = GenerationDraft.objects.create(id=draft_id, generation_key=request_key, session_key=session_key,
                created_by=user, project_id=current.project_id, reference_group=current, device_class=device_name,
                device_key=device_name.casefold(), admin_name=current.admin_name, description=current.description,
                source_image_path=src.relative_to(settings.MEDIA_ROOT).as_posix(),
                crop_image_path=cropped.relative_to(settings.MEDIA_ROOT).as_posix(), crop_box=crop_box,
                source_sha256=source_hash, crop_sha256=crop_hash, state="prepared")
            if previous:
                transaction.on_commit(lambda: _remove_files(previous))
        return draft
    except IntegrityError:
        shutil.rmtree(folder, ignore_errors=True)
        existing = GenerationDraft.objects.filter(generation_key=request_key).first()
        if existing and matches(existing):
            return existing
        raise ValueError("The device was already prepared. Refresh the list.") from None
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def remove_device(group, draft_id, *, user, session_key):
    with transaction.atomic():
        current = _lock_group(group)
        _owned(current, user, session_key)
        _editable(current)
        draft = current.devices.filter(pk=draft_id, state="prepared").first()
        if not draft:
            raise ValueError("This prepared device is no longer available.")
        draft.delete()
        transaction.on_commit(lambda: _remove_files(draft))


def start_group(group, *, user, session_key):
    with transaction.atomic():
        current = _lock_group(group)
        _owned(current, user, session_key)
        if current.frozen_at:
            return current
        _editable(current)
        devices = list(current.devices.all())
        if not devices:
            raise ValueError("Prepare at least one reference device.")
        for d in devices:
            if (d.project_id != current.project_id or d.created_by_id != current.created_by_id or
                    d.state != "prepared" or d.device_key != d.device_class.strip().casefold()):
                raise ValueError("The prepared device collection is inconsistent.")
            image_bytes(d)
        now = timezone.now()
        current.devices.update(state="queued")
        current.state, current.frozen_at = ReferenceGroup.State.QUEUED, now
        current.save(update_fields=["state", "frozen_at", "updated_at"])
        transaction.on_commit(lambda: dispatch(current.pk))
    return current


def refresh_state(group_id):
    with transaction.atomic():
        ReferenceGroup.objects.filter(pk=group_id).update(updated_at=timezone.now())
        group = ReferenceGroup.objects.get(pk=group_id)
        if not group.frozen_at:
            return group.state
        # A stopped publisher can be reviewed without repeating successful inference.
        group.devices.filter(state__in=["ready", "submitting"], claim_token__isnull=False,
            claim_until__lt=timezone.now()).update(state="attention", claim_token=None, claim_until=None,
                processing_error="Publication was interrupted. Review and approve this device.")
        states = list(group.devices.values_list("state", flat=True))
        publishing = group.devices.filter(state="ready", claim_token__isnull=False).exists()
        if states and all(s == "submitted" for s in states) and not group.devices.filter(published_reference__isnull=True).exists():
            state = ReferenceGroup.State.COMPLETED
        elif "processing" in states or "submitting" in states or publishing:
            state = ReferenceGroup.State.PROCESSING
        elif "queued" in states:
            state = ReferenceGroup.State.QUEUED
        elif states and all(s == "failed" for s in states):
            state = ReferenceGroup.State.FAILED
        else:
            state = ReferenceGroup.State.ATTENTION
        values = {"state": state}
        if state == ReferenceGroup.State.COMPLETED and not group.completed_at:
            values["completed_at"] = timezone.now()
        ReferenceGroup.objects.filter(pk=group_id).update(**values)
        return state


def retry_device(draft, *, user, session_key):
    image_bytes(draft)
    with transaction.atomic():
        changed = GenerationDraft.objects.filter(pk=draft.pk, reference_group__frozen_at__isnull=False,
            reference_group__created_by=user, reference_group__session_key=session_key,
            state="failed", revision=draft.revision).update(state="queued", processing_error="",
                claim_token=None, claim_until=None, revision=F("revision") + 1,
                perception=None, original_perception=None, verification=None, corrections=[])
        if not changed:
            raise ValueError("Only a failed device can be retried.")
        transaction.on_commit(lambda: dispatch(draft.reference_group_id))
    refresh_state(draft.reference_group_id)


def process_device(draft_id):
    token = uuid.uuid4()
    now = timezone.now()
    cfg = load_settings()
    lease = now + timedelta(seconds=max(120, cfg.total_deadline_s + 90))
    with transaction.atomic():
        changed = GenerationDraft.objects.filter(pk=draft_id, reference_group__frozen_at__isnull=False).filter(
            Q(state="queued") | Q(state="processing", claim_until__lt=now)).update(
                state="processing", claim_token=token, claim_until=lease)
        if changed:
            active = GenerationDraft.objects.filter(reference_group__isnull=False, state="processing",
                claim_until__gte=now).count() + InspectionDraft.objects.filter(state="processing",
                claim_until__gte=now).count()
            if active > cfg.max_concurrency:
                GenerationDraft.objects.filter(pk=draft_id, claim_token=token).update(
                    state="queued", claim_token=None, claim_until=None)
                changed = 0
    if not changed:
        return
    draft = GenerationDraft.objects.select_related("reference_group", "project").get(pk=draft_id)
    refresh_state(draft.reference_group_id)
    try:
        group = draft.reference_group
        if (draft.project_id != group.project_id or draft.created_by_id != group.created_by_id or
                draft.device_key != draft.device_class.strip().casefold()):
            raise ValueError("The reference device identity is inconsistent.")
        if draft.project.is_archived:
            raise ValueError("The project is archived.")
        crop = image_bytes(draft)
        verification = None
        if adaptive_configured():
            metadata, _, verification = inspect_adaptive_bytes(crop, "reference.png")
        else:
            metadata, _ = inspect_hierarchical_bytes(crop, "reference.png")
        metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), cfg.secrets()))
        result = parse_perception(metadata)
        if not result.image or result.image.sha256 != digest(crop) or structural_errors(result):
            raise ValueError("The generated evidence is incomplete or does not match the crop. Retry this device.")
        overlay = regenerate_overlay(draft_file(draft, draft.crop_image_path), metadata)
        # Each claim gets its own annotation path, so an expired worker cannot overwrite newer evidence.
        annotation = draft_file(draft, draft.crop_image_path).parent / f"annotated-{token}.jpg"
        write_bytes(annotation, overlay)
        changed = GenerationDraft.objects.filter(pk=draft_id, claim_token=token, state="processing").update(
            perception=metadata, original_perception=metadata, verification=verification, corrections=[],
            annotation_path=annotation.relative_to(settings.MEDIA_ROOT).as_posix(), annotation_sha256=digest(overlay),
            state="ready", processing_error="", claim_until=timezone.now() + timedelta(seconds=120),
            row_dispositions={}, updated_at=timezone.now())
        if not changed:
            annotation.unlink(missing_ok=True)
            return
        draft.refresh_from_db()
        from .phase5 import signature_required
        from ..views import publish_reference, _submission_errors
        errors = _submission_errors(draft, {})
        if is_hierarchical(metadata):
            from .phase4 import reference_label_errors
            errors.extend(reference_label_errors(metadata))
        if not errors and not (is_hierarchical(metadata) and signature_required()):
            response = publish_reference(draft, {}, user=group.created_by)
            if response.status_code == 200:
                refresh_state(group.pk)
                return
            errors = ["Reference validation needs attention. Open the device to review it."]
        message = (" ".join(errors) if errors else "Review the image and approve its wiring configuration.")
        GenerationDraft.objects.filter(pk=draft_id, state="ready").update(
            state="attention", processing_error=message[:500], claim_token=None, claim_until=None)
    except Exception as exc:
        log.warning("Reference processing failed for %s (%s)", draft_id, type(exc).__name__)
        error = redact(str(exc), cfg.secrets())[:500] if isinstance(exc, ValueError) else "Processing failed. Retry this device."
        GenerationDraft.objects.filter(pk=draft_id, claim_token=token, state="processing").update(
            state="failed", processing_error=error, claim_token=None, claim_until=None)
        # Publication or annotation failures after the claim was released remain reviewable.
        GenerationDraft.objects.filter(pk=draft_id, state="ready").update(
            state="attention", processing_error=error, claim_token=None, claim_until=None)
    finally:
        refresh_state(draft.reference_group_id)


def _run(draft_id):
    close_old_connections()
    try:
        process_device(draft_id)
    except Exception:
        log.exception("Reference queue job failed for %s", draft_id)
    finally:
        close_old_connections()
        with _lock:
            _running.discard(str(draft_id))


def dispatch(group_id=None):
    global _executor
    now = timezone.now()
    pending_groups = ReferenceGroup.objects.filter(state__in=["queued", "processing"])
    if group_id:
        pending_groups = pending_groups.filter(pk=group_id)
    for pending_id in pending_groups.values_list("pk", flat=True):
        refresh_state(pending_id)
    query = GenerationDraft.objects.filter(reference_group__frozen_at__isnull=False).filter(
        Q(state="queued") | Q(state="processing", claim_until__lt=now))
    if group_id:
        query = query.filter(reference_group_id=group_id)
    ids = list(query.order_by("created_at").values_list("id", flat=True))
    if not ids:
        return
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=load_settings().max_concurrency, thread_name_prefix="reference")
        for draft_id in ids:
            if str(draft_id) not in _running:
                _running.add(str(draft_id))
                _executor.submit(_run, draft_id)


def wait_for_workers():
    while True:
        with _lock:
            if not _running:
                return
        time.sleep(0.1)
