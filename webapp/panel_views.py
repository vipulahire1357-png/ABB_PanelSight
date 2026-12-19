"""Panel preparation and queue endpoints."""
import hashlib
import json
import uuid

from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_POST

from .access import actor, projects_for
from .models import InspectionDraft, PanelInspectionBatch
from .services import panels
from .services.inspections import eligible_references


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
    batches = PanelInspectionBatch.objects.filter(session_key=request.session.session_key,
        created_by=actor(request), project__in=projects_for(request, "inspect")).select_related("project")
    rows = []
    signature = []
    for batch in batches:
        state = panels.refresh_state(batch.id)
        batch.state = state
        devices = list(batch.devices.select_related("golden_reference").order_by("created_at"))
        inspections = {i.source_draft_id: i for i in batch.inspections.all()}
        for draft in devices:
            upper, lower = (draft.perception or {}).get("upper", []), (draft.perception or {}).get("lower", [])
            draft.ferrule_rows = [{"upper": upper[i] if i < len(upper) else None,
                                   "lower": lower[i] if i < len(lower) else None}
                                  for i in range(max(len(upper), len(lower)))]
            draft.result_record = inspections.get(draft.id)
        rows.append({"batch": batch, "devices": devices,
                     "terminal": state in {panels.B.READY, panels.B.ERROR, panels.B.SUBMITTED}})
        signature.append((str(batch.id), state, [(str(d.id), d.state, d.revision, d.last_error,
            d.result_record.comparison_status if d.result_record else "") for d in devices]))
    return {"panel_rows": rows, "queue_signature": hashlib.sha256(
        json.dumps(signature, default=str).encode()).hexdigest()}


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
    return JsonResponse({"ok": True, "signature": context["queue_signature"],
                         "html": render_to_string("webapp/_panel_queue.html", context, request=request)})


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
    return JsonResponse({"ok": True, "inspection_ids": [str(r.id) for r in records]})
