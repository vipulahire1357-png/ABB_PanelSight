"""Panel preparation and queue endpoints."""
import hashlib
import io
import json
import uuid

from PIL import Image

from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_POST

from .access import actor, advanced_preview_allowed, projects_for
from .models import InspectionDraft, PanelInspectionBatch
from .services import panels
from .services import panel_output
from .services.inspections import eligible_references
from .services.storage import draft_file


def error(exc, status=400):
    return JsonResponse({"ok": False, "error": str(exc)}, status=status)


def payload(request, keys):
    data = json.loads(request.body or b"{}")
    if not isinstance(data, dict) or set(data) != set(keys):
        raise ValueError("Invalid request fields.")
    return data


def owned_draft(request, draft_id):
    if not request.session.session_key:
        raise Http404
    draft = InspectionDraft.objects.select_related("golden_reference", "project").filter(
        _session_scope(request), pk=draft_id, created_by=actor(request),
        panel_preparation=True, project__in=projects_for(request, "inspect")).first()
    if draft is None:
        raise Http404
    return draft


def _session_scope(request):
    key = request.session.session_key
    return Q(batch__isnull=True, session_key=key) | Q(batch__session_key=key)


def owned_batch(request, batch_id):
    if not request.session.session_key:
        raise Http404
    batch = PanelInspectionBatch.objects.filter(pk=batch_id, session_key=request.session.session_key,
        created_by=actor(request), project__in=projects_for(request, "inspect")).first()
    if batch is None:
        raise Http404
    return batch


def queue_context(request):
    return panel_output.build_queue(request, projects_for(request, "inspect"))


@require_GET
def inspect_page(request):
    if not request.session.session_key:
        request.session.create()
    projects = list(projects_for(request, "inspect", active=True))
    # Existing single-device drafts remain accessible until finished or discarded.
    legacy = InspectionDraft.objects.filter(session_key=request.session.session_key,
        panel_preparation=False, project__in=projects,
        state__in=[panels.S.UPLOADED, panels.S.PROCESSING, panels.S.READY, panels.S.ERROR,
                   panels.S.SUBMITTING]).exists()
    if legacy:
        from .inspection_views import inspect_page as legacy_page
        return legacy_page(request)
    context = request.session.get("panelsight_panel_context", {})
    selected = str(request.GET.get("project") or context.get("project", ""))
    bound_project = next((p for p in projects if str(p.id) == context.get("project")), None)
    if bound_project and context.get("panel") and panels.pending(
            request.session.session_key, bound_project, context["panel"], actor(request)).exists():
        selected = str(bound_project.id)
    project = next((p for p in projects if str(p.id) == selected), None)
    panel_id = context.get("panel", "") if context.get("project") == selected else ""
    inspector = context.get("inspector", "") if panel_id else ""
    drafts = list(panels.pending(request.session.session_key, project, panel_id, actor(request))) if project and panel_id else []
    refs = eligible_references(project) if project else []
    if request.GET.get("project") and context.get("project") != selected:
        # A different project never inherits the pending panel context.
        panel_id, inspector = "", ""
    panels.dispatch()
    panels.resume_comparisons()
    recoverable = PanelInspectionBatch.objects.none()
    if request.user.is_authenticated:
        recoverable = PanelInspectionBatch.objects.filter(
            created_by=request.user, project__in=projects_for(request, "inspect", active=True),
        ).exclude(session_key=request.session.session_key).exclude(state=panels.B.SUBMITTED).select_related("project")
    return render(request, "webapp/panel_inspect.html", {
        "active_page": "inspect", "projects": projects, "selected_project": selected if project else "",
        "advanced_preview_allowed": advanced_preview_allowed(request),
        "panel_id": panel_id, "inspector_name": inspector, "pending_devices": drafts,
        "recoverable_batches": recoverable,
        "references": [{"reference_id": r["reference_id"], "device_name": r["binding"].reference.registered_name}
                       for r in refs], **queue_context(request),
    })


@require_POST
def resume(request, batch_id):
    """Explicitly transfer an authenticated owner's unfinished batch to this session."""
    if not request.user.is_authenticated:
        raise Http404
    if not request.session.session_key:
        request.session.create()
    batch = PanelInspectionBatch.objects.filter(
        pk=batch_id, created_by=request.user, project__in=projects_for(request, "inspect", active=True),
    ).exclude(state=panels.B.SUBMITTED).first()
    if not batch:
        raise Http404
    PanelInspectionBatch.objects.filter(pk=batch.id, created_by=request.user).update(session_key=request.session.session_key)
    return redirect("webapp:inspect")


@require_GET
def panel_references(request, project_id):
    project = projects_for(request, "inspect", active=True).filter(pk=project_id).first()
    if not project:
        return error("Select an active project.", 404)
    return JsonResponse({"ok": True, "references": [
        {"reference_id": r["reference_id"], "device_name": r["binding"].reference.registered_name}
        for r in eligible_references(project)]})


@require_POST
def prepare(request):
    if not request.session.session_key:
        request.session.create()
    try:
        project_id = uuid.UUID(request.POST.get("project_id", ""))
    except (ValueError, TypeError, AttributeError):
        return error("Select an active project.")
    project = projects_for(request, "inspect", active=True).filter(pk=project_id).first()
    if not project:
        return error("Select an active project.")
    try:
        draft = panels.prepare_device(session_key=request.session.session_key, user=actor(request), project=project,
            panel_id=request.POST.get("panel_id"), inspector=request.POST.get("inspector_name"),
            reference_id=uuid.UUID(request.POST.get("reference_id", "")),
            request_key=uuid.UUID(request.POST.get("request_key", "")), upload=request.FILES.get("image"),
            crop_box=json.loads(request.POST.get("crop", "{}")),
            replace_id=uuid.UUID(request.POST["replace_id"]) if request.POST.get("replace_id") else None)
    except (ValueError, TypeError, OSError, IntegrityError) as exc:
        return error(exc)
    request.session["panelsight_panel_context"] = {
        "project": str(project.id), "panel": draft.panel_id, "inspector": draft.associate_name}
    return JsonResponse({"ok": True, "draft_id": str(draft.id)})


@require_POST
def remove(request, draft_id):
    draft = owned_draft(request, draft_id)
    try:
        panels.remove_pending(draft)
    except ValueError as exc:
        return error(exc, 409)
    if not panels.pending(request.session.session_key, draft.project, draft.panel_id, actor(request)).exists():
        request.session.pop("panelsight_panel_context", None)
    return JsonResponse({"ok": True})


@require_POST
def start(request, project_id):
    project = projects_for(request, "inspect", active=True).filter(pk=project_id).first()
    if not project or not request.session.session_key:
        return error("Select an active project.", 404)
    try:
        data = payload(request, {"panel_id", "inspector_name", "request_key", "draft_ids"})
        ids = [str(uuid.UUID(str(v))) for v in data["draft_ids"]]
        batch = panels.start_batch(session_key=request.session.session_key, user=actor(request), project=project,
            panel_id=data["panel_id"], inspector=data["inspector_name"], request_key=uuid.UUID(data["request_key"]),
            draft_ids=ids)
    except (ValueError, TypeError, KeyError) as exc:
        return error(exc, 409)
    request.session["panelsight_panel_context"] = {"project": str(project.id), "panel": batch.panel_id,
                                                   "inspector": batch.inspector_name}
    panels.dispatch(batch.id)
    return JsonResponse({"ok": True, "batch_id": str(batch.id)})


@require_GET
def queue(request):
    panels.dispatch()
    panels.resume_comparisons()
    context = queue_context(request)
    response = {"ok": True, "signature": context["queue_signature"]}
    if request.GET.get("signature") != context["queue_signature"]:
        response["page"] = context["queue_page"].number
        for key, template in (("html", "_panel_queue.html"), ("summary", "_panel_queue_summary.html"),
                              ("pages", "_panel_queue_pages.html")):
            response[key] = render_to_string("webapp/" + template, context, request=request)
    return JsonResponse(response)


@require_GET
def device_output(request, draft_id):
    draft = owned_draft(request, draft_id)
    if draft.state != panels.S.READY or not draft.batch_id:
        return error("Device observations are unavailable.", 409)
    context = panel_output.review_data(draft)
    return JsonResponse({"ok": True, "revision": draft.revision,
                         "html": render_to_string("webapp/_panel_device_output.html", context, request=request)})


@require_GET
def thumbnail(request, draft_id):
    draft = owned_draft(request, draft_id)
    if not draft.crop_image_path or not draft.crop_sha256:
        raise Http404
    etag = '"thumb-v1-' + draft.crop_sha256 + '"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponse(status=304)
    else:
        try:
            data = draft_file(draft, draft.crop_image_path).read_bytes()
            if hashlib.sha256(data).hexdigest() != draft.crop_sha256:
                raise ValueError("Image integrity check failed.")
            with Image.open(io.BytesIO(data)) as image:
                image.thumbnail((160, 110))
                output = io.BytesIO()
                image.convert("RGB").save(output, format="JPEG", quality=85)
        except (OSError, ValueError):
            raise Http404 from None
        response = HttpResponse(output.getvalue(), content_type="image/jpeg")
    response["ETag"] = etag
    response["Cache-Control"] = "private, max-age=3600"
    return response


@require_POST
def retry(request, draft_id):
    draft = owned_draft(request, draft_id)
    try:
        panels.retry_device(draft)
    except (ValueError, OSError) as exc:
        return error(exc, 409)
    panels.dispatch(draft.batch_id)
    return JsonResponse({"ok": True})


@require_POST
def submit(request, batch_id):
    batch = owned_batch(request, batch_id)
    try:
        records = panels.submit_batch(batch)
    except (ValueError, OSError, IntegrityError) as exc:
        return error(exc, 409)
    panels.resume_comparisons(batch.id)
    return JsonResponse({"ok": True, "inspection_ids": [str(r.id) for r in records]})
