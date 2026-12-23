"""Vertical reference preparation and durable per-device processing."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import json
import logging
import re
from functools import wraps
from pathlib import Path
import shutil
import threading
import time
import uuid
from urllib.parse import urlsplit
from pydantic import ValidationError

from django.conf import settings
from django.db import IntegrityError, OperationalError, close_old_connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from inspection_engine.exceptions import ConfigError, PanelSightError
from inspection_engine.redaction import redact
from ..models import GenerationDraft, InspectionDraft, ReferenceGroup
from .hierarchy import is_hierarchical, parse_perception, structural_errors
from .admission import AdmissionTimeout
from .panels import clean_label
from .perception import (adaptive_configured, crop_png, decode_upload,
                         load_web_engine_settings as load_settings,
                         inspect_reference_adaptive_bytes as inspect_adaptive_bytes,
                         inspect_reference_hierarchical_bytes as inspect_hierarchical_bytes, regenerate_overlay)
from .storage import draft_dir, draft_file, write_bytes

log = logging.getLogger(__name__)
_lock = threading.Lock()
_publication_lock = threading.Lock()
_executor = None
_running = set()


def retry_locked(function):
    """Retry short database operations on SQLite lock contention."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        for attempt in range(80):
            try:
                return function(*args, **kwargs)
            except OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == 79:
                    raise
                time.sleep(min(.02 * (attempt + 1), .2))
    return wrapped


@retry_locked
def update_draft(query, **values):
    return query.update(**values)


@retry_locked
def get_draft(draft_id):
    return GenerationDraft.objects.select_related("reference_group__created_by", "project").get(pk=draft_id)


class ReferenceFailure(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class GroupConflict(ValueError):
    def __init__(self, group):
        self.group = group
        super().__init__("This project already has a reference group for that Vertical ID.")


def reference_settings():
    """Validate local ABBY configuration without opening a connection."""
    try:
        cfg = load_settings()
        key = cfg.require_api_key()
        if any(ord(c) < 32 or ord(c) > 126 for c in key):
            raise ConfigError("ABBY_API_KEY contains invalid header characters.")
        if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in cfg.endpoint):
            raise ConfigError("ABBY endpoint contains invalid characters.")
        endpoint = urlsplit(cfg.endpoint)
        if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username or endpoint.password or
                endpoint.query or endpoint.fragment or not endpoint.path or endpoint.port == 0):
            raise ConfigError("ABBY endpoint must be an HTTPS URL without credentials, query or fragment.")
        if (not cfg.model.strip() or any(ord(c) < 32 or ord(c) > 126 for c in cfg.auth_scheme) or
                any(ord(c) < 32 or ord(c) == 127 for c in cfg.model) or
                not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", cfg.auth_header)):
            raise ConfigError("ABBY model or authentication scheme is invalid.")
        cfg.tls_verify()
        return cfg
    except (ConfigError, ValueError, OSError) as exc:
        # URL parsing errors can contain supplied values. Report only known configuration messages.
        message = str(exc) if isinstance(exc, ConfigError) else "ABBY endpoint or TLS configuration is invalid."
        if "cfg" in locals():
            message = redact(message, cfg.secrets())
        raise ReferenceFailure("config_error", message) from None


def _check_perception(metadata, crop):
    error = metadata.get("error") or {}
    raw = metadata.get("raw_provider_evidence") or {}
    if raw.get("truncated"):
        raise ReferenceFailure("abby_response_truncated", "ABBY returned a truncated response. Check output limits before retrying.")
    if error:
        raise ReferenceFailure(error.get("code") or "inference_error", error.get("message") or "ABBY inference failed.")
    if metadata.get("status") == "ERROR":
        issues = metadata.get("issues") or []
        if any(i.get("code") == "PROVIDER_ISSUE" for i in issues):
            detail = " ".join(i.get("message", "") for i in issues if i.get("code") == "PROVIDER_ISSUE")
            raise ReferenceFailure("image_invalid", detail or "Image quality requires recapture or a new crop.")
    try:
        result = parse_perception(metadata)
        if not is_hierarchical(metadata) or not result.image or result.image.sha256 != digest(crop):
            raise ValueError("The generated evidence does not match the prepared crop.")
        errors = structural_errors(result)
        if errors:
            raise ValueError(" ".join(errors))
        return result
    except ValidationError:
        raise ReferenceFailure("evidence_validation", "Perception metadata does not match the expected schema.") from None
    except (ValueError, TypeError, KeyError) as exc:
        raise ReferenceFailure("evidence_validation", str(exc)) from None


def _diagnostic(exc, cfg, stage=None):
    code = getattr(exc, "code", None) or "processing_error"
    message = str(exc)
    if code == "response_parse_error" and "truncat" in message.lower():
        code = "abby_response_truncated"
    return redact(f"{code}: {('[' + stage + '] ') if stage else ''}{message}", cfg.secrets() if cfg else [])[:500]


def failure_details(message):
    """Describe a stored failure without exposing provider payloads."""
    code = (message or "").partition(":")[0]
    if code in {"config_error", "abby_auth_error", "abby_model_error"}:
        return {"stage": "Configuration", "category": code, "retry": True,
                "advice": "Correct the ABBY configuration before retrying."}
    if code in {"abby_network_error", "abby_timeout", "abby_rate_limited", "abby_server_error",
                "deadline_exceeded", "abby_empty_response"}:
        return {"stage": "ABBY request", "category": code, "retry": True,
                "advice": "Check connectivity or service availability, then retry."}
    if code in {"response_parse_error", "abby_response_truncated", "abby_response_format_error",
                "abby_request_error", "abby_json_mode_unsupported"}:
        return {"stage": "Response parsing", "category": code, "retry": True,
                "advice": "Check the provider response or output limits before retrying."}
    if code in {"image_invalid", "recapture_required"}:
        return {"stage": "Image validation", "category": code, "retry": False,
                "advice": "Replace the image or crop with a valid capture."}
    if code == "evidence_validation":
        return {"stage": "Evidence validation", "category": code, "retry": False,
                "advice": "Check the stored crop and evidence integrity."}
    if code == "annotation_failed":
        return {"stage": "Annotation", "category": code, "retry": True,
                "advice": "Check draft storage, then retry using the saved inference."}
    if code in {"reference_publication_failed", "reference_validation", "wiring_approval_pending"}:
        return {"stage": "Publication", "category": code, "retry": False,
                "advice": "Review the saved reference and its approval requirements."}
    stage = (message or "").partition(":")[2].strip().partition("]")[0]
    stage = stage[1:].capitalize() if stage.startswith("[") else "Processing"
    return {"stage": stage, "category": code or "processing_error", "retry": True,
            "advice": "Check the server diagnostics before retrying."}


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
    existing = ReferenceGroup.objects.filter(project=project, vertical_key=vertical_id.casefold()).first()
    if existing:
        raise GroupConflict(existing)
    try:
        with transaction.atomic():
            return ReferenceGroup.objects.create(project=project, panel_id=panel_id, vertical_id=vertical_id,
                admin_name=admin_name, description=description, request_key=request_key,
                created_by=user, session_key=session_key)
    except IntegrityError:
        existing = ReferenceGroup.objects.filter(request_key=request_key).first()
        if existing and matches(existing):
            return existing
        existing = ReferenceGroup.objects.filter(project=project, vertical_key=vertical_id.casefold()).first()
        if existing:
            raise GroupConflict(existing) from None
        raise ValueError("The reference group could not be created. Refresh and try again.") from None


def image_bytes(draft):
    try:
        source = draft_file(draft, draft.source_image_path).read_bytes()
        crop = draft_file(draft, draft.crop_image_path).read_bytes()
    except (ValueError, OSError):
        raise ReferenceFailure("evidence_validation", "The prepared image is unavailable.") from None
    if digest(source) != draft.source_sha256 or digest(crop) != draft.crop_sha256:
        raise ReferenceFailure("evidence_validation", "The prepared image failed its integrity check.")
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
    if replace_id and group.frozen_at:
        return replace_failed_device(group, replace_id, user, session_key, device_name, request_key,
                                     source, crop, extension, crop_box)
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


def replace_failed_device(group, draft_id, user, session_key, device_name, request_key,
                          source, crop, extension, crop_box):
    """Replace an unprocessed failed capture while retaining its previous files."""
    reference_settings()
    written = []
    try:
        with transaction.atomic():
            current = _lock_group(group)
            _owned(current, user, session_key)
            if current.project.is_archived:
                raise ValueError("This project is archived.")
            draft = current.devices.filter(pk=draft_id, state="failed", published_reference__isnull=True).first()
            if not draft or draft.device_key != device_name.casefold() or draft.perception:
                raise ValueError("Select the matching failed device without saved inference.")
            folder = draft_file(draft, draft.crop_image_path).parent
            suffix = uuid.uuid4().hex
            src, cropped = folder / f"source-{suffix}{extension}", folder / f"crop-{suffix}.png"
            for path, data in ((src, source), (cropped, crop)):
                write_bytes(path, data)
                written.append(path)
            history = list(draft.row_dispositions.get("replacement_history", []))
            history.append({"source_image_path": draft.source_image_path, "crop_image_path": draft.crop_image_path,
                            "source_sha256": draft.source_sha256, "crop_sha256": draft.crop_sha256})
            draft.source_image_path = src.relative_to(settings.MEDIA_ROOT).as_posix()
            draft.crop_image_path = cropped.relative_to(settings.MEDIA_ROOT).as_posix()
            draft.source_sha256, draft.crop_sha256 = digest(source), digest(crop)
            draft.crop_box, draft.generation_key = crop_box, request_key
            draft.row_dispositions = {"replacement_history": history}
            draft.state, draft.processing_error = "queued", ""
            draft.claim_token = draft.claim_until = None
            draft.revision += 1
            draft.save()
            transaction.on_commit(lambda: dispatch(current.pk), robust=True)
        return draft
    except Exception:
        for path in written:
            path.unlink(missing_ok=True)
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


@retry_locked
def start_group(group, *, user, session_key):
    with transaction.atomic():
        current = _lock_group(group)
        _owned(current, user, session_key)
        if current.frozen_at:
            return current
        _editable(current)
        reference_settings()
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


@retry_locked
def refresh_state(group_id):
    with transaction.atomic():
        ReferenceGroup.objects.filter(pk=group_id).update(updated_at=timezone.now())
        group = ReferenceGroup.objects.get(pk=group_id)
        if not group.frozen_at:
            return group.state
        # A stopped publisher can be reviewed without repeating successful inference.
        expired = Q(claim_until__lt=timezone.now()) | Q(claim_until__isnull=True)
        group.devices.filter(state="ready", claim_token__isnull=False, perception__isnull=False,
            annotation_path="").filter(expired).update(
                state="attention", claim_token=None, claim_until=None,
                processing_error="annotation_failed: Annotation was interrupted. Retry using the saved inference.")
        group.devices.filter(Q(state="submitting") | Q(state="ready", claim_token__isnull=False),
            expired, perception__isnull=False).update(state="attention", claim_token=None, claim_until=None,
                processing_error="reference_publication_failed: Publication was interrupted. Review and approve this device.")
        group.devices.filter(state="submitting", perception__isnull=True).filter(expired).update(
            state="failed", claim_token=None, claim_until=None,
            processing_error="processing_error: Publication was interrupted without saved evidence. Check the device before retrying.")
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
    details = failure_details(draft.processing_error)
    annotation_retry = (draft.state == "attention" and details["category"] == "annotation_failed"
                        and bool(draft.perception))
    if not details["retry"]:
        raise ValueError(details["advice"])
    values = {} if annotation_retry else {"perception": None, "original_perception": None,
                                          "verification": None, "corrections": []}
    with transaction.atomic():
        changed = GenerationDraft.objects.filter(pk=draft.pk, reference_group__frozen_at__isnull=False,
            reference_group__created_by=user, reference_group__session_key=session_key,
            state="attention" if annotation_retry else "failed", revision=draft.revision).update(
                state="queued", processing_error="", claim_token=None, claim_until=None,
                revision=F("revision") + 1, **values)
        if not changed:
            raise ValueError("Only a failed device can be retried.")
        transaction.on_commit(lambda: dispatch(draft.reference_group_id))
    refresh_state(draft.reference_group_id)


@retry_locked
def claim_device(draft_id, token, now, cfg):
    lease = now + timedelta(seconds=max(120, cfg.total_deadline_s + 90))
    with transaction.atomic():
        changed = GenerationDraft.objects.filter(pk=draft_id, reference_group__frozen_at__isnull=False).filter(
            Q(state="queued") | Q(state="processing", claim_until__lt=now) |
            Q(state="processing", claim_until__isnull=True)).update(
                state="processing", claim_token=token, claim_until=lease)
        if changed:
            active = GenerationDraft.objects.filter(reference_group__isnull=False, state="processing",
                claim_until__gte=now).count() + InspectionDraft.objects.filter(state="processing",
                claim_until__gte=now).count()
            if active > cfg.max_concurrency:
                GenerationDraft.objects.filter(pk=draft_id, claim_token=token).update(
                    state="queued", claim_token=None, claim_until=None)
                changed = 0
    return bool(changed)


def process_device(draft_id):
    token = uuid.uuid4()
    now = timezone.now()
    try:
        cfg = load_settings()
    except ConfigError as exc:
        affected = GenerationDraft.objects.filter(pk=draft_id, reference_group__frozen_at__isnull=False).filter(
            Q(state="queued") | Q(state="processing", claim_until__lt=now) |
            Q(state="processing", claim_until__isnull=True))
        group_id = affected.values_list("reference_group_id", flat=True).first()
        if update_draft(affected, state="failed", processing_error=_diagnostic(exc, None, "configuration"),
                        claim_token=None, claim_until=None) and group_id:
            refresh_state(group_id)
        return
    if not claim_device(draft_id, token, now, cfg):
        return
    draft = get_draft(draft_id)
    refresh_state(draft.reference_group_id)
    stage = "configuration"
    try:
        cfg = reference_settings() if not draft.perception else cfg
        group = draft.reference_group
        if (draft.project_id != group.project_id or draft.created_by_id != group.created_by_id or
                draft.device_key != draft.device_class.strip().casefold()):
            raise ValueError("The reference device identity is inconsistent.")
        if draft.project.is_archived:
            raise ValueError("The project is archived.")
        stage = "image validation"
        crop = image_bytes(draft)
        verification = draft.verification
        if draft.perception:
            metadata = draft.perception
        else:
            stage = "inference"
            if adaptive_configured():
                metadata, _, verification = inspect_adaptive_bytes(crop, "reference.png")
            else:
                metadata, _ = inspect_hierarchical_bytes(crop, "reference.png")
            metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), cfg.secrets()))
            if verification is not None:
                verification = json.loads(redact(json.dumps(verification, ensure_ascii=False), cfg.secrets()))
        stage = "evidence validation"
        _check_perception(metadata, crop)
        if not update_draft(GenerationDraft.objects.filter(pk=draft_id, claim_token=token, state="processing"),
                perception=metadata, original_perception=draft.original_perception or metadata,
                verification=verification, state="ready", claim_until=timezone.now() + timedelta(seconds=120)):
            return
        stage = "annotation"
        overlay = regenerate_overlay(draft_file(draft, draft.crop_image_path), metadata)
        # Each claim gets its own annotation path, so an expired worker cannot overwrite newer evidence.
        annotation = draft_file(draft, draft.crop_image_path).parent / f"annotated-{token}.jpg"
        write_bytes(annotation, overlay)
        changed = update_draft(GenerationDraft.objects.filter(pk=draft_id, claim_token=token, state="ready"),
            perception=metadata, original_perception=metadata, verification=verification, corrections=[],
            annotation_path=annotation.relative_to(settings.MEDIA_ROOT).as_posix(), annotation_sha256=digest(overlay),
            state="ready", processing_error="", claim_until=timezone.now() + timedelta(seconds=120),
            row_dispositions=draft.row_dispositions, updated_at=timezone.now())
        if not changed:
            annotation.unlink(missing_ok=True)
            return
        draft = get_draft(draft_id)
        stage = "publication"
        from .phase5 import signature_required
        from ..views import publish_reference, _submission_errors
        errors = _submission_errors(draft, {})
        if is_hierarchical(metadata):
            from .phase4 import reference_label_errors
            errors.extend(reference_label_errors(metadata))
        if not errors and not (is_hierarchical(metadata) and signature_required()):
            # Publication writes files and several related rows. Serialize it within
            # this process while leaving inference concurrent.
            with _publication_lock:
                response = retry_locked(publish_reference)(draft, {}, user=group.created_by)
            if response.status_code == 200:
                refresh_state(group.pk)
                return
            try:
                details = json.loads(response.content)
                reason = details.get("error") or " ".join(details.get("errors") or [])
            except (ValueError, TypeError):
                reason = ""
            errors = [f"reference_publication_failed: {reason or 'Open the device to review it.'}"]
        message = ("reference_validation: " + " ".join(errors) if errors and not errors[0].startswith("reference_publication_failed:")
                   else errors[0] if errors else "wiring_approval_pending: Review the image and approve its wiring configuration.")
        update_draft(GenerationDraft.objects.filter(pk=draft_id, state="ready", revision=draft.revision).filter(
            Q(claim_token=token) | Q(claim_token__isnull=True)),
            state="attention", processing_error=redact(message, cfg.secrets())[:500], claim_token=None, claim_until=None)
    except AdmissionTimeout:
        update_draft(GenerationDraft.objects.filter(pk=draft_id, claim_token=token, state="processing"),
            state="queued", processing_error="capacity_busy: Waiting for inference capacity.", claim_token=None, claim_until=None)
    except Exception as exc:
        cause_type = type(exc).__name__
        if stage == "annotation":
            exc = ReferenceFailure("annotation_failed", "Could not store the annotation. Check draft storage and retry.")
        elif stage == "publication":
            exc = ReferenceFailure("reference_publication_failed", "Publication failed. Review the saved reference and storage.")
        elif not isinstance(exc, (PanelSightError, ValueError)):
            exc = ReferenceFailure("processing_error", "Processing failed. Check the server configuration before retrying.")
        error = _diagnostic(exc, cfg, stage)
        log.warning("Reference processing failed for %s at %s (%s, cause %s)", draft_id, stage,
                    getattr(exc, "code", type(exc).__name__), cause_type)
        update_draft(GenerationDraft.objects.filter(pk=draft_id, claim_token=token, state="processing"),
            state="failed", processing_error=error, claim_token=None, claim_until=None)
        # Publication or annotation failures after the claim was released remain reviewable.
        update_draft(GenerationDraft.objects.filter(pk=draft_id, state="ready", claim_token=token),
            state="attention", processing_error=error, claim_token=None, claim_until=None)
    finally:
        refresh_state(draft.reference_group_id)


@retry_locked
def is_queued(draft_id):
    return GenerationDraft.objects.filter(pk=draft_id, state="queued").exists()


def _run(draft_id):
    close_old_connections()
    released = False
    try:
        while True:
            process_device(draft_id)
            # Check and release the local slot together so a concurrent retry
            # cannot be skipped by dispatch while this job is exiting.
            with _lock:
                if not is_queued(draft_id):
                    _running.discard(str(draft_id))
                    released = True
                    break
            # A competing queue may temporarily own all capacity.
            time.sleep(1)
    except Exception:
        log.error("Reference queue job failed for %s", draft_id)
    finally:
        close_old_connections()
        if not released:
            with _lock:
                _running.discard(str(draft_id))


@retry_locked
def dispatch(group_id=None):
    global _executor
    now = timezone.now()
    pending_groups = ReferenceGroup.objects.filter(state__in=["queued", "processing"])
    if group_id:
        pending_groups = pending_groups.filter(pk=group_id)
    for pending_id in pending_groups.values_list("pk", flat=True):
        refresh_state(pending_id)
    query = GenerationDraft.objects.filter(reference_group__frozen_at__isnull=False).filter(
        Q(state="queued") | Q(state="processing", claim_until__lt=now) |
        Q(state="processing", claim_until__isnull=True))
    if group_id:
        query = query.filter(reference_group_id=group_id)
    ids = list(query.order_by("created_at").values_list("id", flat=True))
    if not ids:
        return
    with _lock:
        if _executor is None:
            try:
                limit = load_settings().max_concurrency
            except ConfigError:
                limit = 1  # Workers record configuration failures without contacting ABBY.
            _executor = ThreadPoolExecutor(max_workers=limit, thread_name_prefix="reference")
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
