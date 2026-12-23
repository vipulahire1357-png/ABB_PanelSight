"""HTTP workflow; business and perception work lives in services."""
from __future__ import annotations
import json
import logging
import hashlib
import shutil
import uuid
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.db import IntegrityError, OperationalError, transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from inspection_engine import load_settings
from inspection_engine.issue_policy import operator_perception_notes
from inspection_engine.schemas import PerceptionResult, ProcessingStatus
from inspection_engine.redaction import redact
from spatial_engine.exceptions import SpatialError
from .forms import GoldenReferenceForm, ProjectForm
from .access import actor, projects_for
from .models import GenerationDraft, GoldenReference, Project
from .services.projects import archive_project, create_project
from .services.perception import (adaptive_configured, crop_png, decode_upload, inspect_adaptive_bytes,
                                  inspect_hierarchical_bytes as inspect_bytes, regenerate_overlay)
from .services.hierarchy import edit_hierarchy, is_hierarchical, parse_perception, reference_errors, validate_reviewed
from .services.storage import draft_dir, draft_file, draft_path, reference_path, write_bytes
from .services.history import HistoryError, file_spec, open_verified

logger = logging.getLogger(__name__)


def _json_error(message, status=400):
    return JsonResponse({"ok": False, "error": str(message)}, status=status)

def _draft_for_session(request, draft_id):
    if not request.session.session_key:
        raise Http404
    from django.db.models import Q
    return get_object_or_404(GenerationDraft.objects.filter(
        Q(reference_group__isnull=True, session_key=request.session.session_key) |
        Q(reference_group__session_key=request.session.session_key, reference_group__created_by=request.user)
    ), id=draft_id, created_by=request.user)

@require_GET
def setup(request):
    from django.db.models import Count, Q
    from .access import advanced_preview_allowed
    from .models import ReferenceGroup
    from .reference_group_views import group_fragment

    if not request.session.session_key:
        request.session.create()
    projects = list(projects_for(request, "admin", active=True))
    project_ids = {str(p.pk) for p in projects}
    selected = request.GET.get("project", "")
    if selected not in project_ids:
        selected = str(projects[0].pk) if projects else ""
    filter_project = request.GET.get("filter_project", selected or "all")
    if filter_project not in project_ids and filter_project != "all":
        filter_project = selected or "all"
    visible = ReferenceGroup.objects.filter(project_id__in=project_ids).filter(
        Q(state="completed") | Q(created_by=request.user)).select_related("project")
    filter_groups = visible if filter_project == "all" else visible.filter(project_id=filter_project)
    verticals = list(filter_groups.order_by("vertical_key").values_list("vertical_key", "vertical_id").distinct())
    vertical = request.GET.get("vertical", "")
    if vertical not in {key for key, _ in verticals}:
        vertical = ""
    if vertical:
        filter_groups = filter_groups.filter(vertical_key=vertical)
    records = list(filter_groups.annotate(device_count=Count("devices"),
        completed_count=Count("devices", filter=Q(devices__state="submitted"))))
    for group in records:
        group.can_open = group.state == "completed" or (group.created_by_id == request.user.pk and
            group.session_key == request.session.session_key)
        group.can_resume = group.created_by_id == request.user.pk and not group.can_open
        group.can_poll = (group.created_by_id == request.user.pk and group.session_key == request.session.session_key
                          and group.state in ("queued", "processing"))
    current = None
    try:
        group_id = uuid.UUID(request.GET.get("group", ""))
        current = visible.filter(pk=group_id, created_by=request.user,
                                 session_key=request.session.session_key).first()
    except (ValueError, TypeError, AttributeError):
        pass
    if current:
        selected = str(current.project_id)
    suggestions = {}
    for project_id, panel_id, vertical_id in ReferenceGroup.objects.filter(
            project_id__in=project_ids).values_list("project_id", "panel_id", "vertical_id"):
        entry = suggestions.setdefault(str(project_id), {"panels": [], "verticals": []})
        if panel_id not in entry["panels"]:
            entry["panels"].append(panel_id)
        if vertical_id not in entry["verticals"]:
            entry["verticals"].append(vertical_id)
    legacy = GoldenReference.objects.filter(reference_group__isnull=True, project_id__in=project_ids).select_related("project")
    if filter_project != "all":
        legacy = legacy.filter(project_id=filter_project)
    if vertical:
        legacy = legacy.none()
    context = {"active_page": "setup", "projects": projects, "selected_project": selected,
        "filter_project": filter_project, "vertical": vertical, "verticals": verticals,
        "groups": records, "legacy_references": legacy, "current_group": current,
        "admin_name": current.admin_name if current else request.session.get("panelsight_admin", ""),
        "group_context": group_fragment(request, current) if current else None,
        "suggestions": suggestions, "group_request_key": uuid.uuid4(), "device_request_key": uuid.uuid4(),
        "advanced_preview_allowed": advanced_preview_allowed(request)}
    # Preserve access to unfinished references created by the previous workflow.
    draft = GenerationDraft.objects.filter(reference_group__isnull=True, session_key=request.session.session_key,
        created_by=request.user, project__in=projects).exclude(state="submitted").first()
    context["draft"] = draft
    if draft and draft.perception:
        context["operator_notes"] = operator_perception_notes(draft.perception)
    if draft and is_hierarchical(draft.perception) and draft.state == "ready":
        from .services.phase5 import signature_required
        context["wiring_required"] = signature_required()
        from .services.phase4 import project_admin, reference_evidence
        if not project_admin(request.user, draft.project):
            if context["wiring_required"]:
                context["wiring_error"] = "An authenticated administrator is required to review this wiring configuration."
        else:
            stage = "crop"
            try:
                crop = draft_path(draft.crop_image_path).read_bytes()
                stage = "spatial evidence"
                source = draft.original_perception if draft.verification else draft.perception
                evidence = reference_evidence(source, crop, "draft", 1, verification=draft.verification)
                stage = "wiring proposal"
                from .services.phase5 import approval_proposal
                context["wiring_proposal"] = approval_proposal(draft.perception, crop, draft=draft, evidence=evidence)
            except (OSError, ValueError, SpatialError) as exc:
                logger.warning("Reference wiring preparation failed for draft %s at %s (%s)", draft.id, stage, type(exc).__name__)
                if context["wiring_required"]:
                    context["wiring_error"] = "Wiring configuration could not be generated. Check the server log and regenerate the reference."
    return render(request, "webapp/inspection_setup.html", context)

@require_GET
def setup_references(request, project_id):
    project = projects_for(request, "admin", active=True).filter(pk=project_id).first()
    if not project:
        return _json_error("Select an active project.", 404)
    refs = GoldenReference.objects.filter(project=project, reference_group__isnull=True).select_related("project")
    return JsonResponse({"ok": True, "references": [{
        "id": str(ref.id), "name": ref.selection_name, "project": ref.project.name,
        "admin": ref.admin_name, "submitted_at": ref.submitted_at.strftime("%Y-%m-%d %H:%M"),
        "thumbnail": reverse("webapp:reference_image", args=[ref.id, "annotated"]),
        "detail": reverse("webapp:reference_detail", args=[ref.id]),
    } for ref in refs]})

@require_POST
def project_create(request):
    form = ProjectForm(request.POST)
    if not form.is_valid():
        return _json_error(" ".join(form.errors.get("name", ["Check the project fields."])))
    try:
        project = create_project(form.cleaned_data["name"], form.cleaned_data["description"], user=actor(request))
    except ValueError as exc:
        return _json_error(exc)
    return JsonResponse({"ok": True, "id": str(project.id), "name": project.name})

@require_POST
def project_archive(request, project_id):
    project = get_object_or_404(Project, id=project_id, is_archived=False)
    archive_project(project)
    return JsonResponse({"ok": True})

@require_POST
def generate_reference(request):
    # Accept the former field name from older clients.
    fields = request.POST.copy()
    if not fields.get("device_name") and fields.get("device_class"):
        fields["device_name"] = fields["device_class"]
    form = GoldenReferenceForm(fields, request.FILES)
    if not form.is_valid():
        return _json_error(" ".join(str(e) for e in form.errors.values()))
    project = projects_for(request, "admin", active=True).filter(id=form.cleaned_data["project_id"]).first()
    if project is None:
        return _json_error("Select an active project.")
    device_name = form.cleaned_data["device_name"]
    previous = None
    previous_id = form.cleaned_data.get("supersedes_reference_id")
    if previous_id:
        previous = GoldenReference.objects.filter(pk=previous_id, project=project, reference_group__isnull=True, device_class__iexact=device_name).first()
        if not previous or GoldenReference.objects.filter(project=project, reference_group__isnull=True, device_class__iexact=device_name,
                                                          version__gt=previous.version).exists():
            return _json_error("Select the latest version of this Device Class.", 409)
    elif GoldenReference.objects.filter(project=project, reference_group__isnull=True, device_class__iexact=device_name).exists():
        return _json_error("A Golden Reference already exists. Create a new version from its reference row.", 409)
    key = form.cleaned_data["generation_key"]
    existing = GenerationDraft.objects.filter(generation_key=key, session_key=request.session.session_key, reference_group__isnull=True).first()
    if existing:
        if (existing.project_id != project.id or existing.device_class != device_name or
                existing.admin_name != form.cleaned_data["admin_name"] or existing.supersedes_reference_id != previous_id):
            return _json_error("This request key is already bound to a different reference.", 409)
        return JsonResponse({"ok": True, "draft_id": str(existing.id), "reused": True})
    upload = form.cleaned_data.get("image")
    if upload is None:
        return _json_error("Upload or capture an image before generating the reference.")
    request.session["panelsight_admin"] = form.cleaned_data["admin_name"]
    # The common engine owns supported formats, byte and pixel limits, corruption and EXIF validation.
    try:
        source_bytes = upload.read()
        loaded = decode_upload(source_bytes, Path(upload.name).name)
        crop_bytes = crop_png(loaded, json.loads(form.cleaned_data["crop"]))
    except Exception as exc:
        return _json_error(exc)
    if loaded.source_format not in {"JPEG", "PNG", "WEBP"}:
        return _json_error("Only JPG, JPEG, PNG and WEBP images are supported.")
    if not request.session.session_key:
        request.session.create()
    draft_id = uuid.uuid4()
    try:
        draft = GenerationDraft.objects.create(
            id=draft_id, generation_key=key, session_key=request.session.session_key, created_by=actor(request),
            project=project, device_class=device_name, supersedes_reference=previous,
            admin_name=form.cleaned_data["admin_name"], description=form.cleaned_data["description"],
            crop_box=json.loads(form.cleaned_data["crop"]), state="processing")
    except IntegrityError:
        draft = GenerationDraft.objects.filter(generation_key=key, session_key=request.session.session_key, reference_group__isnull=True).first()
        if draft:
            return JsonResponse({"ok": True, "draft_id": str(draft.id), "reused": True})
        return _json_error("This request is already being processed. Refresh the page and review its status.", 409)
    folder = None
    try:
        folder = draft_dir(request.session.session_key, str(draft.id))
        source_name = Path(upload.name).name
        suffix = Path(source_name).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(loaded.source_format, ".img")
        src = folder / f"source{suffix}"
        crop_file = folder / "crop.png"
        write_bytes(src, source_bytes)
        write_bytes(crop_file, crop_bytes)
        rel_src = src.relative_to(settings.MEDIA_ROOT).as_posix()
        rel_crop = crop_file.relative_to(settings.MEDIA_ROOT).as_posix()
        draft.source_image_path, draft.crop_image_path = rel_src, rel_crop
        draft.save(update_fields=["source_image_path", "crop_image_path", "updated_at"])
        verification = None
        if adaptive_configured():
            metadata, overlay, verification = inspect_adaptive_bytes(crop_bytes, "reference.png")
        else:
            metadata, overlay = inspect_bytes(crop_bytes, "reference.png")
        metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), load_settings().secrets()))
        if metadata.get("device"):
            metadata["device"]["name"] = draft.device_class
        if overlay:
            overlay = regenerate_overlay(crop_file, metadata)
        draft.perception = metadata
        draft.original_perception = json.loads(json.dumps(metadata))
        draft.verification = verification
        draft.state = "ready"
        draft.revision = 1
        if overlay:
            write_bytes(folder / "annotated.jpg", overlay)
        draft.save(update_fields=["source_image_path", "crop_image_path", "perception", "original_perception", "verification", "state", "revision", "updated_at"])
    except Exception as exc:
        if folder and folder.exists():
            shutil.rmtree(folder)
        draft.source_image_path = ""
        draft.crop_image_path = ""
        draft.state = "error"
        draft.perception = {"error": {"code": "generation_error", "message": "Generation failed while processing or saving the selected crop."}}
        draft.save(update_fields=["source_image_path", "crop_image_path", "state", "perception", "updated_at"])
        return JsonResponse({"ok": True, "draft_id": str(draft.id), "warning": "Generation failed; the error is available for review."})
    return JsonResponse({"ok": True, "draft_id": str(draft.id)})

def _save_reference_corrections(request, draft, revision, metadata, corrections, row_dispositions):
    overlay = regenerate_overlay(draft_path(draft.crop_image_path), metadata)
    annotation_path = draft_path(draft.crop_image_path).parent / f"annotated-r{revision + 1}.jpg"
    written = False
    try:
        with transaction.atomic():
            eligible = GenerationDraft.objects.filter(id=draft.id, session_key=draft.session_key,
                state__in=["ready", "attention"], revision=revision, claim_token__isnull=True)
            if draft.reference_group_id:
                eligible = eligible.filter(reference_group__created_by=request.user,
                                           reference_group__session_key=request.session.session_key)
            claimed = eligible.update(revision=revision + 1)
            if not claimed:
                return _json_error("This draft changed in another request. Reload it before editing.", 409)
            write_bytes(annotation_path, overlay)
            written = True
            draft.perception, draft.corrections = metadata, corrections
            draft.state = "attention" if draft.reference_group_id else "ready"
            if draft.reference_group_id:
                draft.annotation_path = annotation_path.relative_to(settings.MEDIA_ROOT).as_posix()
                draft.annotation_sha256 = hashlib.sha256(overlay).hexdigest()
            draft.row_dispositions, draft.revision = row_dispositions, revision + 1
            draft.save(update_fields=["perception", "corrections", "row_dispositions", "revision", "state", "annotation_path", "annotation_sha256", "updated_at"])
    except Exception:
        if written:
            annotation_path.unlink(missing_ok=True)
        raise
    return JsonResponse({"ok": True, "revision": draft.revision, "metadata": draft.perception})


@require_POST
def correct_draft(request, draft_id):
    draft = _draft_for_session(request, draft_id)
    if draft.state not in ("ready", "attention") or not isinstance(draft.perception, dict):
        return _json_error("This draft has no editable generated result.", 409)
    try:
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object.")
        revision = int(payload.get("revision", -1))
        edits = payload.get("edits", {})
        if not isinstance(edits, dict):
            raise ValueError("Edits must be an object keyed by observation ID.")
        if revision != draft.revision:
            return _json_error("This draft changed in another request. Reload it before editing.", 409)
        if is_hierarchical(draft.perception):
            from django.utils import timezone
            if payload.get("row_dispositions"):
                raise ValueError("Hierarchical row evidence is read-only.")
            metadata, corrections = edit_hierarchy(draft.perception, edits, corrections=draft.corrections,
                actor=draft.admin_name, revision=revision, timestamp=timezone.now().isoformat())
            response = _save_reference_corrections(request, draft, revision, metadata, corrections, {})
            if response.status_code == 200 and payload.get("refresh_wiring_token") is True:
                from .services.phase4 import project_admin
                from .services.phase5 import approval_proposal
                if not project_admin(request.user, draft.project):
                    return _json_error("An administrator must review the wiring configuration.", 403)
                try:
                    proposal = approval_proposal(draft.perception, draft_path(draft.crop_image_path).read_bytes(), draft=draft)
                except (OSError, ValueError, SpatialError) as exc:
                    logger.warning("Updated wiring proposal failed for draft %s (%s)", draft.id, type(exc).__name__)
                    return _json_error("Corrections were saved. Reload the reference to refresh its wiring evidence.", 409)
                data = json.loads(response.content)
                data["wiring_token"] = proposal["token"]
                return JsonResponse(data)
            return response
        result = PerceptionResult.model_validate(draft.perception)
        allowed = {"DEVICE": (result.device, "name") if result.device else (None, None)}
        allowed.update({o.obs_id: (o, "text") for o in result.observations()})
        # Explicitly reject unknown IDs, fields (especially all coordinates), and malformed values.
        for obs_id, fields in edits.items():
            if obs_id not in allowed or not isinstance(fields, dict) or not fields:
                raise ValueError("Unknown observation ID or invalid edit.")
            obj, text_field = allowed[obs_id]
            if obs_id == "DEVICE":
                raise ValueError("Device Name comes from the registered reference details.")
            if obj is None:
                raise ValueError("Device observation is not present.")
            permitted = {text_field, "status"} if obs_id != "DEVICE" else {"name"}
            if set(fields) - permitted:
                raise ValueError("Only device and OCR labels and observation status can be corrected; coordinates are read-only.")
            for field, value in fields.items():
                if field == "status":
                    if value not in {"ok", "unreadable", "ambiguous", "occluded"}:
                        raise ValueError("Invalid observation status.")
                elif not isinstance(value, str) or len(value) > 200:
                    raise ValueError("Corrected labels must be text of at most 200 characters.")
                else:
                    value = redact(value, load_settings().secrets())
                old = getattr(obj, field)
                if old != value:
                    from django.utils import timezone
                    draft.corrections.append({"obs_id": obs_id, "field": field, "before": old, "after": value,
                                              "admin_name": draft.admin_name, "timestamp": timezone.now().isoformat(),
                                              "revision": draft.revision + 1})
                    setattr(obj, field, value)
        row_dispositions = payload.get("row_dispositions", {})
        if not isinstance(row_dispositions, dict) or set(row_dispositions) - {"upper", "lower", "unassigned_confirmed"}:
            raise ValueError("Invalid row review decisions.")
        if "unassigned_confirmed" in row_dispositions and not isinstance(row_dispositions["unassigned_confirmed"], bool):
            raise ValueError("Unassigned review confirmation must be true or false.")
        if any(v not in {"empty", "not_visible", "partial", "present"} for k, v in row_dispositions.items() if k != "unassigned_confirmed"):
            raise ValueError("Invalid row review decision.")
        for row in ("upper", "lower"):
            if row in row_dispositions:
                old = getattr(result.rows, row)
                if old != row_dispositions[row]:
                    from django.utils import timezone
                    draft.corrections.append({"obs_id": f"ROW_{row.upper()}", "field": "disposition", "before": old,
                                              "after": row_dispositions[row], "admin_name": draft.admin_name,
                                              "timestamp": timezone.now().isoformat(), "revision": draft.revision + 1})
                setattr(result.rows, row, row_dispositions[row])
        if row_dispositions.get("unassigned_confirmed") and result.unassigned and not draft.row_dispositions.get("unassigned_confirmed"):
            # Keep the original unassigned records visible and require explicit admin review.
            from django.utils import timezone
            draft.corrections.append({"obs_id": "UNASSIGNED", "field": "reviewed", "before": False,
                                      "after": True, "admin_name": draft.admin_name, "timestamp": timezone.now().isoformat(),
                                      "revision": draft.revision + 1})
        return _save_reference_corrections(request, draft, revision, result.model_dump(mode="json"),
                                           draft.corrections, row_dispositions)
    except (ValueError, TypeError, KeyError) as exc:
        return _json_error(exc)
    except OSError:
        return _json_error("Could not save the regenerated annotation. The draft remains unchanged.", 500)

def _submission_errors(draft, payload):
    if "image_reviewed" in payload and payload["image_reviewed"] is not True:
        return ["Review the reference image before submitting."]
    try:
        if is_hierarchical(draft.perception):
            result = parse_perception(draft.perception)
            validate_reviewed(draft.original_perception, draft.perception, draft.corrections)
            if isinstance(payload.get("wiring_approval"), dict) and payload["wiring_approval"].get("image_reviewed") is True:
                return []
            return reference_errors(result, payload)
        result = PerceptionResult.model_validate(draft.perception)
        if payload.get("image_reviewed") is True:
            return []
    except Exception:
        return ["Generated perception metadata is invalid."]
    errors = []
    if result.status == ProcessingStatus.ERROR:
        errors.append("An ERROR result cannot be submitted.")
    if any(issue.severity == "error" for issue in result.issues):
        errors.append("The perception result contains blocking validation errors.")
    if result.device is None:
        errors.append("The target device must be localized.")
    if result.device_id is None or not result.device_id.text or not result.device_id.text.strip():
        errors.append("Device ID OCR must be resolved.")
    elif result.device_id.status != "ok":
        errors.append("Device ID status must be resolved before submission.")
    observations = result.observations()
    for obs in observations:
        if not obs.text or not obs.text.strip() or obs.status != "ok":
            errors.append(f"Resolve OCR for {obs.obs_id} before submission.")
        if obs.box_px is None or not obs.box_valid:
            errors.append(f"{obs.obs_id} has no validated bounding box.")
    if result.device is not None and (result.device.box_px is None or not result.device.box_valid):
        errors.append("Device bounding box is invalid.")
    image_info = result.image
    width = image_info.original_width if image_info else 0
    height = image_info.original_height if image_info else 0
    for observation in ([result.device] if result.device else []) + observations:
        box = observation.box_px
        if not image_info or not box or len(box) != 4 or not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height):
            errors.append(f"{observation.obs_id} has a bounding box outside the canonical crop.")
    for row_name, observations_in_row in (("upper", result.upper), ("lower", result.lower)):
        disposition = draft.row_dispositions.get(row_name)
        row_state = result.rows.model_dump().get(row_name)
        effective_disposition = disposition or row_state
        if observations_in_row and effective_disposition in {"empty", "not_visible"}:
            errors.append(f"{row_name.title()} row contains observations and cannot be marked {effective_disposition}.")
        if not observations_in_row and row_state not in {"empty", "not_visible", "partial"} and disposition not in {"empty", "not_visible", "partial"}:
            errors.append(f"Review the {row_name} row and mark it empty, not visible, or partial.")
    if "confirmed" in payload and payload["confirmed"] is not True:
        errors.append("Golden Reference submission was declined.")
    return errors

@require_POST
def submit_reference(request, draft_id):
    draft = _draft_for_session(request, draft_id)
    try:
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict):
            return _json_error("Submission body must be a JSON object.")
    except json.JSONDecodeError:
        return _json_error("Invalid submission payload.")
    return publish_reference(draft, payload, user=request.user)


def publish_reference(draft, payload, *, user, session_key=None):
    if draft.state != "ready" or not draft.perception:
        return _json_error("This draft is not ready for submission.", 409)
    if not Project.objects.filter(id=draft.project_id, is_archived=False).exists():
        return _json_error("Archived projects cannot receive new Golden References.", 409)
    previous = draft.supersedes_reference
    version = previous.version + 1 if previous else 1
    if (previous and (previous.project_id != draft.project_id or
            previous.device_class.casefold() != draft.device_class.casefold())):
        return _json_error("The previous reference belongs to another Device Class.", 409)
    group = draft.reference_group
    if group:
        if (group.project_id != draft.project_id or not group.frozen_at or previous or
                group.created_by_id != draft.created_by_id or draft.device_key != draft.device_class.strip().casefold()):
            return _json_error("The reference group or device identity is inconsistent.", 409)
        if GoldenReference.objects.filter(reference_group=group, device_key=draft.device_key).exists():
            return _json_error("This device reference has already been published.", 409)
    elif GoldenReference.objects.filter(project=draft.project, reference_group__isnull=True,
            device_class__iexact=draft.device_class, version__gte=version).exists():
        return _json_error("A Golden Reference version already exists for this Device Class.", 409)
    errors = _submission_errors(draft, payload)
    if (is_hierarchical(draft.perception) and not
            (isinstance(payload.get("wiring_approval"), dict) and payload["wiring_approval"].get("image_reviewed") is True)):
        from .services.phase4 import reference_label_errors
        try:
            errors.extend(reference_label_errors(draft.perception))
        except ValueError:
            errors.append("Generated hierarchical perception is invalid.")
    if errors:
        return JsonResponse({"ok": False, "errors": errors}, status=422)
    ref_id = uuid.uuid4()
    folder = reference_path(draft.project.name, str(draft.project.folder_id), draft.device_class, str(ref_id))
    ext = Path(draft.source_image_path).suffix.lower()
    try:
        resolve = (lambda path: draft_file(draft, path)) if group else draft_path
        source = resolve(draft.source_image_path).read_bytes()
        cropped = resolve(draft.crop_image_path).read_bytes()
    except (OSError, ValueError):
        return _json_error("Draft image files are missing or unavailable; generate the reference again.", 409)
    if group and (hashlib.sha256(source).hexdigest() != draft.source_sha256 or
                  hashlib.sha256(cropped).hexdigest() != draft.crop_sha256):
        return _json_error("The prepared reference image failed its integrity check.", 409)
    try:
        result = parse_perception(draft.perception)
        original = parse_perception(draft.original_perception)
        if is_hierarchical(draft.perception):
            validate_reviewed(draft.original_perception, draft.perception, draft.corrections)
        digest = hashlib.sha256(cropped).hexdigest()
        if (not result.image or not original.image or result.image.sha256 != digest or original.image.sha256 != digest or
                result.inspection_id != original.inspection_id or
                (result.image.original_width, result.image.original_height) !=
                (original.image.original_width, original.image.original_height)):
            return _json_error("The canonical crop does not match the generated perception.", 409)
        overlay = regenerate_overlay(draft_path(draft.crop_image_path), draft.perception)
    except Exception:
        return _json_error("Could not rebuild the canonical annotation from this draft.", 409)
    from django.utils import timezone
    phase4 = phase5 = None
    if is_hierarchical(draft.perception):
        from hierarchical_comparison.signature import SignatureError
        from .services.phase4 import reference_evidence, review_definitions
        from .services.phase5 import reference_signature
        try:
            definitions = review_definitions(payload, user, draft.project, draft.perception)
            phase4 = reference_evidence(draft.original_perception if draft.verification else draft.perception,
                cropped, ref_id, version, definitions, verification=draft.verification)
            phase5 = reference_signature(payload, user, draft, phase4, ref_id, version)
        except PermissionError as exc:
            return _json_error(exc, 403)
        except SignatureError as exc:
            return JsonResponse({"ok": False, "errors": exc.errors}, status=422)
        except (OSError, ValueError, SpatialError) as exc:
            return _json_error(exc, 422)
    metadata = {"metadata_schema_version": ("panelsight.golden_reference.v2" if is_hierarchical(draft.perception)
                                             else "panelsight.golden_reference.v1"),
                "golden_reference_id": str(ref_id), "version": version,
                "project": {"id": str(draft.project_id), "folder_id": str(draft.project.folder_id), "name": draft.project.name},
                "device_class": {"id": str(ref_id), "name": draft.device_class},
                "device_name": draft.device_class, "admin_name": draft.admin_name,
                "description": draft.description, "crop_box": draft.crop_box, "submitted_at": timezone.now().isoformat(),
                "filenames": {"source": f"0000_source{ext}", "image": "0000_golden_reference.png",
                              "annotated": "0000_golden_reference_annotated.jpg", "metadata": "0000_golden_reference.json"},
                "image_hashes": {"source_sha256": hashlib.sha256(source).hexdigest(),
                                 "canonical_sha256": hashlib.sha256(cropped).hexdigest(),
                                 "annotated_sha256": hashlib.sha256(overlay).hexdigest()},
                "perception": draft.perception, "original_perception": draft.original_perception,
                "corrections": draft.corrections,
                "coordinate_conventions": draft.perception.get("coordinates", {}),
                "processing_warnings": draft.perception.get("issues", []),
                "provider": draft.perception.get("provider", {}), "metrics": draft.perception.get("metrics", {})}
    if group:
        metadata["reference_group"] = {"id": str(group.id), "project_id": str(group.project_id),
            "source_panel_id": group.panel_id, "vertical_id": group.vertical_id, "device_name": draft.device_class}
    if phase4 is not None:
        metadata["phase4"] = phase4
    if phase5 is not None:
        metadata["phase5"] = phase5
    if group:
        from .services.perception import load_web_engine_settings
        engine_settings = load_web_engine_settings()
    else:
        engine_settings = load_settings()
    metadata = json.loads(redact(json.dumps(metadata, ensure_ascii=False), engine_settings.secrets()))
    claim_token = uuid.uuid4() if group else None
    claim_values = {"state": "submitting"}
    if group:
        from django.utils import timezone
        claim_values.update(claim_token=claim_token, claim_until=timezone.now() + timedelta(minutes=5))
    eligible = GenerationDraft.objects.filter(id=draft.id, session_key=draft.session_key,
        state="ready", revision=draft.revision)
    if group and session_key is not None:
        eligible = eligible.filter(reference_group__created_by=user, reference_group__session_key=session_key)
    claimed = eligible.update(**claim_values)
    if not claimed:
        return _json_error("This draft changed or was already submitted.", 409)
    created_folder = False
    try:
        folder.mkdir(parents=True, exist_ok=False)
        created_folder = True
        images_dir, metadata_dir = folder / "Images", folder / "Metadata"
        images_dir.mkdir(parents=True, exist_ok=False)
        metadata_dir.mkdir(parents=True, exist_ok=False)
        source_name, crop_name, annotation_name, metadata_name = f"0000_source{ext}", "0000_golden_reference.png", "0000_golden_reference_annotated.jpg", "0000_golden_reference.json"
        write_bytes(images_dir / source_name, source)
        write_bytes(images_dir / crop_name, cropped)
        write_bytes(images_dir / annotation_name, overlay)
        write_bytes(metadata_dir / metadata_name, (json.dumps(metadata, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        reference_root = Path(settings.REFERENCE_ROOT).resolve()
        relative = lambda path: path.resolve().relative_to(reference_root).as_posix()
        with transaction.atomic():
            current = GenerationDraft.objects.select_for_update().get(id=draft.id, session_key=draft.session_key)
            if (current.state != "submitting" or current.revision != draft.revision or
                    (group and current.claim_token != claim_token)):
                raise ValueError("The draft changed before submission.")
            if not Project.objects.filter(id=draft.project_id, is_archived=False).exists():
                raise ValueError("Project was archived before the reference could be submitted.")
            reference = GoldenReference.objects.create(
                id=ref_id, project=draft.project, reference_group=group, device_key=draft.device_key if group else "",
                device_class=draft.device_class, submitted_by=draft.created_by,
                version=version, supersedes=previous,
                device_name=metadata["device_name"], admin_name=draft.admin_name,
                description=draft.description, image_path=relative(images_dir / source_name),
                cropped_image_path=relative(images_dir / crop_name), annotated_image_path=relative(images_dir / annotation_name),
                metadata_path=relative(metadata_dir / metadata_name), metadata=metadata,
                original_metadata=metadata["original_perception"], corrections=metadata["corrections"],
                crop_box=draft.crop_box)
            current.state = "submitted"
            current.published_reference = reference
            current.claim_token = current.claim_until = None
            current.processing_error = ""
            current.save(update_fields=["state", "published_reference", "claim_token", "claim_until",
                                        "processing_error", "updated_at"])
    except IntegrityError:
        if created_folder and folder.exists():
            shutil.rmtree(folder)
        reset = GenerationDraft.objects.filter(id=draft.id, state="submitting", revision=draft.revision)
        if group:
            reset = reset.filter(claim_token=claim_token)
        reset.update(state="ready", claim_token=None, claim_until=None)
        return _json_error("A Golden Reference for this Device Class was submitted concurrently.", 409)
    except Exception as exc:
        if created_folder and folder.exists():
            shutil.rmtree(folder)
        reset = GenerationDraft.objects.filter(id=draft.id, state="submitting", revision=draft.revision)
        if group:
            reset = reset.filter(claim_token=claim_token)
        if group and isinstance(exc, OperationalError):
            from .services.reference_groups import update_draft
            update_draft(reset, state="ready", claim_token=None, claim_until=None)
            raise
        reset.update(state="ready", claim_token=None, claim_until=None)
        return _json_error("Could not store this Golden Reference. The draft remains available for retry.", 500)
    return JsonResponse({"ok": True, "reference_id": str(reference.id)})

@require_GET
def reference_detail(request, reference_id):
    ref = get_object_or_404(GoldenReference.objects.select_related("project"), id=reference_id)
    try:
        stream, _ = open_verified(file_spec(ref, ref, "reference", "metadata"))
        stream.close()
    except HistoryError:
        return _json_error("Reference evidence failed verification.", 409)
    response = JsonResponse({"id": str(ref.id), "project": ref.project.name, "device_class": ref.device_class,
                             "device_name": ref.registered_name, "admin_name": ref.admin_name,
                             "description": ref.description, "metadata": ref.metadata})
    response["Cache-Control"] = "private, no-store"
    return response

@require_GET
def draft_image(request, draft_id, kind):
    draft = _draft_for_session(request, draft_id)
    paths = {"source": draft.source_image_path, "crop": draft.crop_image_path}
    if kind == "annotated":
        paths[kind] = draft.annotation_path or (f"{Path(draft.crop_image_path).parent.as_posix()}/annotated-r{draft.revision}.jpg" if draft.revision > 1 else f"{Path(draft.crop_image_path).parent.as_posix()}/annotated.jpg")
    if kind not in paths or not paths[kind]:
        raise Http404
    try:
        path = draft_file(draft, paths[kind])
    except (ValueError, OSError, RuntimeError):
        raise Http404 from None
    if not path.is_file():
        raise Http404
    content_type = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    response = FileResponse(path.open("rb"), content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    return response

@require_GET
def reference_image(request, reference_id, kind):
    ref = get_object_or_404(GoldenReference.objects.select_related("project"), id=reference_id)
    role = {"source": "source", "crop": "canonical", "annotated": "annotated"}.get(kind)
    if not role:
        raise Http404
    try:
        stream, content_type = open_verified(file_spec(ref, ref, "reference", role))
    except HistoryError:
        return _json_error("Reference evidence failed verification.", 409)
    response = FileResponse(stream, content_type=content_type)
    response["Cache-Control"] = "private, no-store"
    return response
