"""Inspection Setup endpoints for vertical Golden References."""
import hashlib
import json
import logging
import uuid

from django.db.models import Count, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .forms import ReferenceDeviceForm, ReferenceGroupForm
from .models import GenerationDraft, GoldenReference, Project, ReferenceGroup
from .services import reference_groups as groups
from .services.hierarchy import is_hierarchical
from .services.panel_output import review_data
from .services.phase5 import approval_proposal, signature_required
from .services.storage import draft_file
from .services.history import HistoryError, file_spec, open_verified
from . import views
from inspection_engine.exceptions import PanelSightError

log = logging.getLogger(__name__)


def error(message, status=400):
    return JsonResponse({"ok": False, "error": str(message)}, status=status)


def form_error(form):
    return error(" ".join(str(e) for errors in form.errors.values() for e in errors))


def owned_group(request, group_id):
    return get_object_or_404(ReferenceGroup.objects.select_related("project"), pk=group_id,
                             created_by=request.user, session_key=request.session.session_key)


@require_POST
def create(request):
    form = ReferenceGroupForm(request.POST)
    if not form.is_valid():
        return form_error(form)
    data = form.cleaned_data
    project = get_object_or_404(Project, pk=data.pop("project_id"), is_archived=False)
    if not request.session.session_key:
        request.session.create()
    try:
        group = groups.create_group(project=project, user=request.user, session_key=request.session.session_key, **data)
    except groups.GroupConflict as exc:
        existing = exc.group
        action = None
        if existing.state == ReferenceGroup.State.COMPLETED:
            action = {"type": "open", "url": reverse("webapp:group_detail", args=[existing.pk]),
                      "group_id": str(existing.pk)}
        elif existing.created_by_id == request.user.pk:
            kind = "open" if existing.session_key == request.session.session_key else "resume"
            action = {"type": kind, "url": reverse("webapp:group_resume", args=[existing.pk]),
                      "group_id": str(existing.pk)}
        message = f"{exc} Status: {existing.get_state_display()}."
        if not action:
            message += " The creating administrator can resume it."
        return JsonResponse({"ok": False, "error": message, "conflict_action": action}, status=409)
    except ValueError as exc:
        return error(exc, 409)
    request.session["panelsight_admin"] = group.admin_name
    return JsonResponse({"ok": True, "group_id": str(group.pk)})


@require_POST
def resume(request, group_id):
    group = get_object_or_404(ReferenceGroup, pk=group_id, created_by=request.user)
    if not request.session.session_key:
        request.session.create()
    ReferenceGroup.objects.filter(pk=group.pk, created_by=request.user).update(session_key=request.session.session_key)
    return JsonResponse({"ok": True, "group_id": str(group.pk)})


@require_POST
def prepare(request, group_id):
    group = owned_group(request, group_id)
    form = ReferenceDeviceForm(request.POST, request.FILES)
    if not form.is_valid():
        return form_error(form)
    try:
        draft = groups.prepare_device(group=group, user=request.user, session_key=request.session.session_key,
                                      upload=form.cleaned_data["image"],
                                      crop_box=form.cleaned_data["crop"], device_name=form.cleaned_data["device_name"],
                                      request_key=form.cleaned_data["request_key"], replace_id=form.cleaned_data["replace_id"])
    except PanelSightError as exc:
        return error(f"{exc.code}: {exc}", 409)
    except (ValueError, OSError) as exc:
        return error(exc, 409)
    except Exception as exc:
        log.warning("Reference preparation failed for group %s (%s)", group.pk, type(exc).__name__)
        return error("The image could not be validated or stored.")
    return JsonResponse({"ok": True, "draft_id": str(draft.pk)})


@require_POST
def remove(request, group_id):
    group = owned_group(request, group_id)
    try:
        draft_id = uuid.UUID(request.POST.get("draft_id", ""))
        groups.remove_device(group, draft_id, user=request.user, session_key=request.session.session_key)
    except (ValueError, TypeError, OSError) as exc:
        return error(exc, 409)
    return JsonResponse({"ok": True})


@require_POST
def generate(request, group_id):
    group = owned_group(request, group_id)
    try:
        groups.start_group(group, user=request.user, session_key=request.session.session_key)
    except (ValueError, OSError) as exc:
        return error(f"{exc.code}: {exc}" if isinstance(exc, groups.ReferenceFailure) else exc, 409)
    return JsonResponse({"ok": True})


@require_POST
def retry(request, draft_id):
    draft = get_object_or_404(GenerationDraft, pk=draft_id, reference_group__created_by=request.user,
                               reference_group__session_key=request.session.session_key)
    try:
        groups.retry_device(draft, user=request.user, session_key=request.session.session_key)
    except (ValueError, OSError) as exc:
        return error(exc, 409)
    return JsonResponse({"ok": True})


def device_rows(group):
    rows = []
    for draft in group.devices.only("id", "reference_group_id", "device_class", "state", "revision", "processing_error",
                                    "perception", "published_reference_id", "claim_token", "created_at").order_by("created_at", "id"):
        p = draft.perception or {}
        devices = [*p.get("devices", []), *p.get("partial_devices", [])]
        ferrules = sum(len(d.get(k, [])) for d in devices for k in ("upper", "lower", "unassigned")) + len(p.get("unassigned", []))
        failure = groups.failure_details(draft.processing_error) if draft.state == "failed" or (
            draft.state == "attention" and draft.processing_error.startswith("annotation_failed:")) else None
        rows.append({"draft": draft, "device_count": len(devices), "ferrule_count": ferrules, "failure": failure,
                     "publishing": bool(draft.claim_token),
                     "approval_pending": draft.processing_error.startswith("wiring_approval_pending:"),
                     "validation_pending": draft.processing_error.startswith(("reference_validation:", "reference_publication_failed:")),
                     "can_expand": bool(p and not draft.claim_token and draft.state in ("ready", "attention", "submitted"))})
    return rows


def group_fragment(request, group):
    rows = device_rows(group)
    manage = group.created_by_id == request.user.pk and group.session_key == request.session.session_key
    for row in rows:
        row["can_retry"] = bool(manage and row["failure"] and row["failure"]["retry"])
        row["can_replace_failed"] = bool(manage and row["draft"].state == "failed" and
                                          row["failure"] and not row["failure"]["retry"])
    completed = sum(row["draft"].state == "submitted" for row in rows)
    signature = hashlib.sha256(json.dumps(
        [group.state, [(str(r["draft"].pk), r["draft"].state, r["draft"].revision, r["draft"].processing_error)
                       for r in rows]], default=str).encode()).hexdigest()
    return {"group": group, "rows": rows, "completed": completed, "total": len(rows),
            "signature": signature, "can_edit": group.state == ReferenceGroup.State.PREPARING,
            "can_manage": manage, "can_replace_failed": any(row["can_replace_failed"] for row in rows),
            "can_resume": group.created_by_id == request.user.pk and group.session_key != request.session.session_key}


@require_GET
def status(request, group_id):
    group = get_object_or_404(ReferenceGroup.objects.select_related("project"), pk=group_id)
    if group.frozen_at and group.created_by_id == request.user.pk and group.session_key == request.session.session_key:
        groups.refresh_state(group.pk)
        group.refresh_from_db()
        groups.dispatch(group.pk)
    context = group_fragment(request, group)
    return JsonResponse({"ok": True, "state": group.state, "signature": context["signature"],
        "completed": context["completed"], "total": context["total"],
        "html": render_to_string("webapp/_reference_workspace.html", context, request=request),
        "detail_html": render_to_string("webapp/_reference_group_detail.html", context, request=request)})


@require_GET
def detail(request, group_id):
    group = get_object_or_404(ReferenceGroup.objects.select_related("project"), pk=group_id)
    context = group_fragment(request, group)
    return JsonResponse({"ok": True, "signature": context["signature"],
        "html": render_to_string("webapp/_reference_group_detail.html", context, request=request)})


@require_GET
def device_detail(request, draft_id):
    draft = get_object_or_404(GenerationDraft.objects.select_related("reference_group", "project", "published_reference"),
                              pk=draft_id, reference_group__isnull=False)
    if draft.state not in ("ready", "attention", "submitted") or not draft.perception:
        return error("Device evidence is not available yet.", 409)
    if draft.state == "submitted":
        ref = draft.published_reference
        if not ref or ref.reference_group_id != draft.reference_group_id or ref.project_id != draft.project_id:
            return error("Published reference identity is inconsistent.", 409)
        try:
            stream, _ = open_verified(file_spec(ref, ref, "reference", "metadata"))
            stream.close()
        except HistoryError:
            return error("Reference evidence failed verification.", 409)
        draft.perception = ref.metadata["perception"]
    context = review_data(draft)
    physical = {d["obs_id"]: d for d in [*(draft.perception.get("devices") or []),
                                          *(draft.perception.get("partial_devices") or [])]}
    observation_groups = []
    for row in context["observations"]:
        group_id = row["device_group"]
        if not observation_groups or observation_groups[-1]["id"] != group_id:
            device = physical.get(group_id, {})
            observation_groups.append({"id": group_id, "name": device.get("registered_device_name"),
                                       "type": device.get("device_type"), "rows": [], "positions": {}})
        section = observation_groups[-1]
        if row["group"] in ("Upper ferrule", "Lower ferrule", "Uncertain row", "Unassigned"):
            section["positions"][row["group"]] = section["positions"].get(row["group"], 0) + 1
            row["position"] = section["positions"][row["group"]]
        section["rows"].append(row)
    context.update({"editable": draft.state != "submitted" and not draft.claim_token and
                    draft.reference_group.created_by_id == request.user.pk and
                    draft.reference_group.session_key == request.session.session_key,
                    "wiring_required": is_hierarchical(draft.perception) and signature_required(),
                    "metadata_json": json.dumps(draft.perception, indent=2, ensure_ascii=False),
                    "observation_groups": observation_groups})
    if context["editable"] and context["wiring_required"]:
        try:
            crop = groups.image_bytes(draft)
            context["wiring_proposal"] = approval_proposal(draft.perception, crop, draft=draft)
        except Exception as exc:
            log.warning("Wiring proposal failed for reference device %s (%s)", draft.pk, type(exc).__name__)
            # A missing proposal must never permit approval.
            context["wiring_error"] = "Wiring evidence is unavailable. Check the stored image and server diagnostics."
    return JsonResponse({"ok": True, "html": render_to_string("webapp/_reference_device_detail.html",
                           context, request=request)})


@require_POST
def correct(request, draft_id):
    response = views.correct_draft(request, draft_id)
    if response.status_code == 200:
        draft = GenerationDraft.objects.get(pk=draft_id)
        GenerationDraft.objects.filter(pk=draft.pk, state="attention").update(
            processing_error=("wiring_approval_pending: Review the corrected reference before approval."
                              if is_hierarchical(draft.perception) and signature_required()
                              else "reference_validation: Review the corrected reference before approval."))
        groups.refresh_state(draft.reference_group_id)
    return response


@require_POST
def publish(request, draft_id):
    draft = get_object_or_404(GenerationDraft.objects.select_related("reference_group", "project"), pk=draft_id,
        reference_group__created_by=request.user, reference_group__session_key=request.session.session_key)
    if draft.state == "submitted":
        return JsonResponse({"ok": True, "reference_id": str(draft.published_reference_id)})
    if draft.state not in ("ready", "attention") or draft.claim_token or not draft.perception:
        return error("This device is not ready for review.", 409)
    try:
        payload = json.loads(request.body or b"{}")
        if not isinstance(payload, dict) or payload.get("revision") != draft.revision:
            return error("The device changed. Reload before approval.", 409)
        groups.image_bytes(draft)
    except (ValueError, OSError):
        return error("The prepared image is invalid or changed.", 409)
    if not GenerationDraft.objects.filter(pk=draft.pk, revision=draft.revision, state__in=("ready", "attention"),
            claim_token__isnull=True, reference_group__created_by=request.user,
            reference_group__session_key=request.session.session_key).update(state="ready"):
        return error("The device changed. Reload before approval.", 409)
    draft.state = "ready"
    response = views.publish_reference(draft, payload, user=request.user, session_key=request.session.session_key)
    if response.status_code != 200:
        message = ("reference_publication_failed: The reference could not be stored. Try again."
                   if response.status_code >= 500 else "reference_validation: Review the reference before approval.")
        GenerationDraft.objects.filter(pk=draft.pk, state="ready", revision=draft.revision).update(
            state="attention", processing_error=message)
    groups.refresh_state(draft.reference_group_id)
    return response


@require_GET
def image(request, draft_id, kind):
    draft = get_object_or_404(GenerationDraft.objects.select_related("published_reference"), pk=draft_id,
                              reference_group__isnull=False)
    if draft.state == "submitted":
        ref = draft.published_reference
        if not ref or ref.reference_group_id != draft.reference_group_id or ref.project_id != draft.project_id:
            return error("Published reference identity is inconsistent.", 409)
        return views.reference_image(request, ref.pk, kind)
    paths = {"source": (draft.source_image_path, draft.source_sha256),
             "crop": (draft.crop_image_path, draft.crop_sha256),
             "annotated": (draft.annotation_path, draft.annotation_sha256)}
    if kind not in paths or not all(paths[kind]):
        raise Http404
    path, expected = paths[kind]
    try:
        file = draft_file(draft, path)
        data = file.read_bytes()
        if groups.digest(data) != expected:
            return error("Reference evidence failed verification.", 409)
    except (OSError, ValueError):
        raise Http404 from None
    from io import BytesIO
    response = FileResponse(BytesIO(data), content_type=("image/jpeg" if kind == "annotated" or file.suffix in (".jpg", ".jpeg")
                           else "image/webp" if file.suffix == ".webp" else "image/png"))
    response["Cache-Control"] = "private, no-store"
    return response
