"""Read-only evidence browser. Every file is resolved through its registered record."""
from urllib.parse import urlencode
from uuid import UUID

from django.http import FileResponse, Http404, JsonResponse
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .models import ComparisonResult, GoldenReference, Inspection
from .access import projects_for
from .services.history import (FOLDERS, IMAGE_ROLES, PREVIEW_LIMIT, HistoryError, availability,
                               file_spec, open_verified, registered_path, _strict_json)
from .services.review import load_report, _current_headers
from .services.comparison_policy import RECOMPARISON, current_policy
from .services.review_presentation import readable

PAGE_SIZE = 25
ROLE_LABELS = {"source": "Original source", "canonical": "Canonical crop", "annotated": "Annotated image",
               "metadata": "Submitted metadata", "json": "Comparison JSON", "annotation": "Comparison annotation"}


def navigation_params(params):
    page = str(params.get("page", ""))
    pending_page = str(params.get("pending_page", ""))
    query = str(params.get("q", ""))[:120]
    return {**({"page": page} if page.isascii() and page.isdigit() and len(page) <= 6 and int(page) > 0 else {}),
            **({"pending_page": pending_page} if pending_page.isascii() and pending_page.isdigit() and len(pending_page) <= 6 and int(pending_page) > 0 else {}),
            **({"q": query} if query else {})}


def folder_url(project_id, reference_id, folder=None, params=None):
    if folder:
        url = reverse("webapp:history_folder", args=[project_id, reference_id, folder])
    else:
        url = reverse("webapp:history_directory", args=[project_id, reference_id])
    query = urlencode(navigation_params(params or {}))
    return url + ("?" + query if query else "")


def _uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise Http404("Invalid identifier.") from None


def _reference(project_id, reference_id, *, full=False):
    query = GoldenReference.objects.select_related("project")
    if not full:
        query = query.defer("metadata", "original_metadata", "corrections", "crop_box")
    return get_object_or_404(query, pk=reference_id, project_id=project_id)


def _file_url(ref, kind, record_id, role, action, params=None, origin=None):
    url = reverse("webapp:history_file", args=[ref.project_id, ref.id, kind, record_id, role, action])
    values = navigation_params(params or {})
    if origin in FOLDERS:
        values["from"] = origin
    query = urlencode(values)
    return url + ("?" + query if query else "")


def _page(items, params):
    from django.core.paginator import Paginator
    return Paginator(items, PAGE_SIZE).get_page(navigation_params(params).get("page", 1))


def _page_url(base, params, page):
    values = navigation_params(params)
    values["page"] = str(page)
    return base + "?" + urlencode(values)


def _entry(ref, record, kind, role, params):
    spec = file_spec(ref, record, kind, role, include_hash=False)
    state = availability(spec)
    name = str(spec.relative or "").replace("\\", "/").rsplit("/", 1)[-1] if state != "Invalid location" else "Invalid registered location"
    origin = "images" if role in IMAGE_ROLES else "metadata"
    return {"name": name or "Unregistered file", "role": ROLE_LABELS[role], "state": state,
            "kind": kind, "panel": getattr(record, "panel_id", ""), "attempt": getattr(record, "attempt_number", None),
            "associate": getattr(record, "associate_name", ""),
            "date": record.submitted_at, "record": record, "record_id": record.id,
            "view": _file_url(ref, kind, record.id, role, "view", params, origin) if state == "Present · unchecked" else "",
            "download": _file_url(ref, kind, record.id, role, "download", params, origin) if state == "Present · unchecked" else "",
            "related": _file_url(ref, kind, record.id, "metadata" if role in IMAGE_ROLES else "canonical", "view", params, origin)}


@require_GET
def history_home(request):
    project = reference = None
    if request.GET.get("project"):
        project = get_object_or_404(projects_for(request, "review"), pk=_uuid(request.GET["project"]))
    if request.GET.get("reference"):
        if not project:
            raise Http404("Select a project first.")
        reference = _reference(project.id, _uuid(request.GET["reference"]))
        if request.GET.get("open"):
            return redirect(folder_url(project.id, reference.id))
    refs = GoldenReference.objects.filter(project=project).only("id", "device_class", "device_name", "project_id").order_by("device_class", "id") if project else GoldenReference.objects.none()
    device_page = None
    devices = []
    if project and request.GET.get("open") and not reference:
        query = refs.select_related("project").only("id", "project_id", "device_class", "device_name", "cropped_image_path",
                                                    "project__name", "project__folder_id").annotate(
            panel_count=Count("inspections__panel_id", distinct=True), attempt_count=Count("inspections"))
        device_page = Paginator(query, PAGE_SIZE).get_page(navigation_params(request.GET).get("page", 1))
        for ref in device_page:
            spec = file_spec(ref, ref, "reference", "canonical", include_hash=False)
            preview = (_file_url(ref, "reference", ref.id, "canonical", "view") + "?raw=1"
                       if availability(spec) == "Present · unchecked" else "")
            devices.append({"reference": ref, "preview": preview, "url": folder_url(project.id, ref.id)})
    base = reverse("webapp:history")
    params = {"project": str(project.id), "open": "1"} if project else {}
    return render(request, "webapp/inspection_history.html", {
        "active_page": "history", "projects": projects_for(request, "review").order_by("name", "id"),
        "project": project, "reference": reference, "references": refs,
        "device_page": device_page, "devices": devices,
        "previous": base + "?" + urlencode({**params, "page": device_page.previous_page_number()}) if device_page and device_page.has_previous() else "",
        "next": base + "?" + urlencode({**params, "page": device_page.next_page_number()}) if device_page and device_page.has_next() else "",
    })


@require_GET
def history_references(request, project_id):
    project = get_object_or_404(projects_for(request, "review"), pk=project_id)
    refs = GoldenReference.objects.filter(project=project).order_by("device_class", "id").values("id", "device_class", "device_name")
    response = JsonResponse({"references": [{"id": str(r["id"]), "name": r["device_class"] or r["device_name"]} for r in refs]})
    response["Cache-Control"] = "private, no-store"
    return response


def _browser_context(request, ref, folder=None):
    return {"active_page": "history", "project": ref.project, "reference": ref, "folder": folder,
            "references": GoldenReference.objects.filter(project=ref.project).only("id", "device_class", "device_name", "project_id").order_by("device_class", "id"),
            "projects": projects_for(request, "review").order_by("name", "id"),
            "directory_url": folder_url(ref.project_id, ref.id)}


@require_GET
def history_directory(request, project_id, reference_id):
    ref = _reference(project_id, reference_id)
    attempt_context = _device_attempts(ref, request)
    if request.GET.get("fragment") == "1":
        return render(request, "webapp/_history_attempts.html", attempt_context)
    inspections = Inspection.objects.filter(golden_reference=ref).count()
    comparisons = ComparisonResult.objects.filter(golden_reference=ref, inspection__golden_reference=ref).count()
    folders = [{"name": f.title(), "count": count, "url": folder_url(project_id, reference_id, f)}
               for f, count in zip(FOLDERS, (3 * (inspections + 1), inspections + 1, comparisons))]
    return render(request, "webapp/history_directory.html", {**_browser_context(request, ref), **attempt_context,
                                                               "folders": folders, "inspection_count": inspections})


def _device_attempts(ref, request):
    query = Inspection.objects.filter(golden_reference=ref).only(
        "id", "panel_id", "attempt_number", "associate_name", "submitted_at", "comparison_status", "panel_batch_id"
    ).order_by("-submitted_at", "-id")
    number = request.GET.get("attempt_page", 1)
    page = Paginator(query, PAGE_SIZE).get_page(number)
    records = list(page.object_list)
    headers, invalid = _current_headers(Inspection.objects.filter(id__in=[r.id for r in records]))
    invalid = set(invalid)
    base = folder_url(ref.project_id, ref.id)
    rows = [{"inspection": r, "status": ("ERROR" if r.id in invalid else RECOMPARISON
             if r.id in headers and not current_policy(headers[r.id]) else r.comparison_status),
             "report": reverse("webapp:inspection_review", args=[r.id]) + "?history=1&device_history=1",
             "evidence": reverse("webapp:history_attempt", args=[ref.project_id, ref.id, r.id])} for r in records]
    for row in rows:
        row["status_label"] = readable(row["status"])
    def page_url(n):
        return base + "?" + urlencode({"attempt_page": n})
    return {"attempt_rows": rows, "attempt_page": page, "reference": ref,
            "attempt_previous": page_url(page.previous_page_number()) if page.has_previous() else "",
            "attempt_next": page_url(page.next_page_number()) if page.has_next() else ""}


@require_GET
def history_attempt(request, project_id, reference_id, inspection_id):
    ref = _reference(project_id, reference_id)
    inspection = get_object_or_404(Inspection, pk=inspection_id, golden_reference=ref)
    images = [_entry(ref, inspection, "inspection", role, {}) for role in IMAGE_ROLES]
    metadata = _entry(ref, inspection, "inspection", "metadata", {})
    revisions = ComparisonResult.objects.filter(inspection=inspection, golden_reference=ref).select_related("inspection").only(
        "id", "revision", "status", "created_at", "result_path", "result_sha256", "annotation_path", "annotation_sha256",
        "inspection__id", "inspection__golden_reference_id"
    ).order_by("-revision")
    revision_rows = []
    for record in revisions:
        url = _file_url(ref, "comparison", record.id, "json", "view")
        present = availability(file_spec(ref, record, "comparison", "json")) == "Present · unchecked"
        revision_rows.append({"record": record, "status_label": readable(record.status),
            "report": reverse("webapp:inspection_review", args=[inspection.id]) +
                      "?" + urlencode({"history": "1", "device_history": "1", "revision": str(record.id)}),
            "json": url if present else "", "database_json": url + "?database=1",
            "annotation": _file_url(ref, "comparison", record.id, "annotation", "view") if record.annotation_path else ""})
    return render(request, "webapp/history_attempt.html", {**_browser_context(request, ref), "inspection": inspection,
        "images": images, "metadata": metadata, "revisions": revision_rows})


@require_GET
def history_folder(request, project_id, reference_id, folder):
    if folder not in FOLDERS:
        raise Http404
    ref = _reference(project_id, reference_id)
    params = navigation_params(request.GET)
    search = params.get("q", "")
    entries = []
    pending_page = pending_previous = pending_next = None
    if folder == "comparisons":
        from django.core.paginator import Paginator
        from django.db.models import Exists, OuterRef
        query = ComparisonResult.objects.filter(golden_reference=ref, inspection__golden_reference=ref).select_related("inspection").defer(
            "result", "inspection__metadata", "inspection__original_perception", "inspection__perception", "inspection__corrections")
        if search:
            from django.db.models import Q
            query = query.filter(Q(inspection__panel_id__icontains=search) | Q(result_path__icontains=search))
        page = _page(query.order_by("inspection__panel_id", "inspection__attempt_number", "revision", "id"), params)
        has_report = ComparisonResult.objects.filter(inspection_id=OuterRef("pk"), golden_reference=ref)
        pending = Inspection.objects.filter(golden_reference=ref).annotate(has_report=Exists(has_report)).filter(has_report=False)
        if search:
            pending = pending.filter(panel_id__icontains=search)
        pending_page = Paginator(pending.order_by("panel_id", "attempt_number", "id").only(
            "id", "panel_id", "attempt_number", "comparison_status", "associate_name", "submitted_at"), PAGE_SIZE).get_page(params.get("pending_page", 1))
        pending_base = folder_url(project_id, reference_id, folder)
        def pending_url(number):
            return pending_base + "?" + urlencode({**params, "pending_page": number})
        pending_previous = pending_url(pending_page.previous_page_number()) if pending_page.has_previous() else ""
        pending_next = pending_url(pending_page.next_page_number()) if pending_page.has_next() else ""
        for record in page.object_list:
            spec = file_spec(ref, record, "comparison", "json", include_hash=False)
            state = availability(spec)
            inspection = record.inspection
            json_url = _file_url(ref, "comparison", record.id, "json", "view", params)
            entries.append({"panel": inspection.panel_id, "attempt": inspection.attempt_number, "inspection_id": inspection.id,
                            "revision": record.revision, "status": record.status, "status_label": readable(record.status), "algorithm": record.algorithm_version,
                            "associate": inspection.associate_name, "submitted": inspection.submitted_at,
                            "config": record.config_version, "date": record.created_at, "state": state,
                            "fingerprint": record.fingerprint, "sha256": record.result_sha256,
                            "report": reverse("webapp:inspection_review", args=[inspection.id]) + "?" + urlencode({"revision": str(record.id), "history": "1", **params}),
                            "json": json_url if state == "Present · unchecked" else json_url + ("&" if params else "?") + "database=1",
                            "database_json": json_url + ("&" if params else "?") + "database=1",
                            "download": _file_url(ref, "comparison", record.id, "json", "download", params) if state == "Present · unchecked" else ""})
    else:
        roles = IMAGE_ROLES if folder == "images" else ("metadata",)
        query = Inspection.objects.filter(golden_reference=ref).defer("metadata", "original_perception", "perception", "corrections", "crop_box")
        if search:
            from django.db.models import Q
            condition = Q(panel_id__icontains=search)
            for field in (("source_image_path", "image_path", "annotated_image_path") if folder == "images" else ("metadata_path",)):
                condition |= Q(**{field + "__icontains": search})
            query = query.filter(condition)
        page = _page(query.order_by("submitted_at", "attempt_number", "id"), params)
        if page.number == 1:
            for role in roles:
                entry = _entry(ref, ref, "reference", role, params)
                if not search or search.casefold() in entry["name"].casefold():
                    entries.append(entry)
        for record in page.object_list:
            for role in roles:
                entry = _entry(ref, record, "inspection", role, params)
                if not search or search.casefold() in record.panel_id.casefold() or search.casefold() in entry["name"].casefold():
                    entries.append(entry)
    base = folder_url(project_id, reference_id, folder)
    return render(request, "webapp/history_folder.html", {**_browser_context(request, ref, folder), "entries": entries, "page": page,
        "search": search, "previous": _page_url(base, params, page.previous_page_number()) if page.has_previous() else "",
        "next": _page_url(base, params, page.next_page_number()) if page.has_next() else "", "folder_title": folder.title(),
        "empty_search": bool(search), "pending_page": pending_page, "pending_previous": pending_previous, "pending_next": pending_next,
        "history_query": urlencode({"history": "1", **params})})


def _record(ref, kind, record_id):
    if kind == "reference":
        if ref.id != record_id:
            raise Http404
        return ref
    if kind == "inspection":
        return get_object_or_404(Inspection, pk=record_id, golden_reference=ref)
    if kind == "comparison":
        return get_object_or_404(ComparisonResult.objects.select_related("inspection"), pk=record_id,
                                 golden_reference=ref, inspection__golden_reference=ref)
    raise Http404


def _safe_filename(path):
    return "".join(c if ord(c) >= 32 and ord(c) != 127 and c not in "/\\" else "_" for c in path.name)[:200] or "evidence"


@require_GET
def history_file(request, project_id, reference_id, kind, record_id, role, action):
    if action not in ("view", "download"):
        raise Http404
    ref = _reference(project_id, reference_id, full=True)
    record = _record(ref, kind, record_id)
    default_folder = "comparisons" if kind == "comparison" else "metadata" if role == "metadata" else "images"
    origin = request.GET.get("from") if request.GET.get("from") in FOLDERS else default_folder
    try:
        spec = file_spec(ref, record, kind, role)
        if kind == "comparison":
            report, problem = load_report(record.inspection, record, verify_file=False)
            if problem:
                raise HistoryError("integrity", "The database comparison record failed integrity checks.")
            if action == "view" and request.GET.get("database") == "1":
                import json
                raw = json.dumps(record.result, ensure_ascii=False, indent=2)
                return render(request, "webapp/history_item.html", {"active_page": "history", "project": ref.project,
                    "reference": ref, "title": f"Comparison revision {record.revision}", "json_text": raw if len(raw.encode()) <= PREVIEW_LIMIT else "",
                    "database_snapshot": True, "back_url": folder_url(project_id, reference_id, "comparisons", request.GET)})
        stream, content_type = open_verified(spec)
    except HistoryError as exc:
        if exc.state == "invalid":
            raise Http404 from None
        return render(request, "webapp/history_error.html", {"active_page": "history", "message": exc.message,
            "state": "Missing file" if exc.state == "missing" else "Integrity check failed",
            "back_url": folder_url(project_id, reference_id, origin, request.GET)},
            status=404 if exc.state == "missing" else 409)
    try:
        path = registered_path(spec)
    except HistoryError:
        stream.close()
        raise Http404 from None
    if action == "download" or (action == "view" and request.GET.get("raw") == "1"):
        response = FileResponse(stream, as_attachment=action == "download", filename=_safe_filename(path), content_type=content_type)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    view_url = _file_url(ref, kind, record.id, role, "view", request.GET, origin)
    raw_url = view_url + ("&" if "?" in view_url else "?") + "raw=1"
    json_text, json_sections = "", []
    is_image = role in IMAGE_ROLES or (kind == "comparison" and role == "annotation")
    if not is_image:
        raw = stream.read(PREVIEW_LIMIT + 1)
        if len(raw) <= PREVIEW_LIMIT:
            import json
            data = _strict_json(raw)
            json_text = json.dumps(data, ensure_ascii=False, indent=2)
            for key in ("project", "device_class", "golden_reference", "original_perception", "perception", "corrections", "image_hashes", "processing_warnings", "provider", "metrics"):
                if key in data:
                    json_sections.append({"name": key.replace("_", " ").title(), "text": json.dumps(data[key], ensure_ascii=False, indent=2)})
    stream.close()
    return render(request, "webapp/history_item.html", {"active_page": "history", "project": ref.project, "reference": ref,
        "title": _safe_filename(path), "role_label": ROLE_LABELS[role], "image": is_image,
        "raw_url": raw_url, "json_text": json_text, "json_sections": json_sections, "download_url": _file_url(ref, kind, record.id, role, "download", request.GET, origin),
        "related_url": _file_url(ref, kind, record.id, "metadata" if role in IMAGE_ROLES else "canonical", "view", request.GET, origin) if kind != "comparison" else "",
        "panel": getattr(record, "panel_id", ""), "attempt": getattr(record, "attempt_number", None),
        "back_url": folder_url(project_id, reference_id, origin, request.GET)})


def comparison_export_state(reference, record):
    """Check the original export independently of the validated database snapshot."""
    try:
        spec = file_spec(reference, record, "comparison", "json")
        stream, _ = open_verified(spec)
        stream.close()
        return "verified"
    except HistoryError as exc:
        return "missing" if exc.state == "missing" else "invalid"
