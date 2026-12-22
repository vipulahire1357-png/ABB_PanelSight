"""Read-only inspection results and explicitly requested comparison retries."""
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .models import ComparisonResult, Inspection, Project
from .access import projects_for
from .services.comparison import ComparisonPersistenceError, compare_inspection
from .services.review import (PENDING, PanelReviewFilters, inspection_scope, load_report,
                              result_listing, review_images, _current_headers)
from .services.comparison_policy import RECOMPARISON, current_policy, record_policy_current
from .services.review_presentation import readable, report_presentation, tone
from .services.hierarchy import is_hierarchical, parse_perception, validate_reviewed
from .history_views import comparison_export_state, folder_url, navigation_params

PAGE_SIZE = 25


def result_projects(request):
    review_ids = projects_for(request, "review", active=True).values_list("id", flat=True)
    inspect_ids = projects_for(request, "inspect", active=True).values_list("id", flat=True)
    return Project.objects.filter(id__in=review_ids) | Project.objects.filter(id__in=inspect_ids)


def result_owner(request, project):
    return (request.user if request.user.is_authenticated and
            not projects_for(request, "review").filter(pk=project.pk).exists() else None)


def _filters(params, *, request, default_project=None, default_panel=None):
    projects = result_projects(request)
    data = params.copy()
    if not data and default_project:
        data["project"] = str(default_project.id)
        data["panel"] = default_panel or ""
    project = None
    try:
        project = projects.filter(pk=UUID(data.get("project", ""))).first()
    except (ValueError, TypeError, AttributeError):
        pass
    scope = inspection_scope(project, result_owner(request, project)) if project else None
    return PanelReviewFilters(data or None, project=project, panel=data.get("panel", ""),
                              projects=projects, inspections=scope)


def _filter_query(form, page=None):
    if not form.is_valid():
        return ""
    data = form.cleaned_data
    values = {"project": str(data["project"].id), "panel": data["panel"]}
    if data["reference"]:
        values["reference"] = str(data["reference"].id)
    if page:
        values["page"] = str(page)
    return urlencode(values)


def _review_url(inspection_id, query, revision=None):
    values = query
    if revision:
        values = f"{values}&revision={revision}" if values else f"revision={revision}"
    return reverse("webapp:inspection_review", args=[inspection_id]) + (f"?{values}" if values else "")


def _active_claim(inspection):
    return bool(inspection.comparison_claim and inspection.comparison_claim_until and
                inspection.comparison_claim_until > timezone.now())


@require_GET
def results(request):
    form = _filters(request.GET, request=request)
    if not form.is_valid():
        incomplete = not request.GET.get("panel") and not request.GET.get("reference")
        invalid_project = bool(request.GET.get("project") and "project" in form.errors)
        return render(request, "webapp/inspection_results.html", {
            "form": form, "active_page": "results", "show_errors": not incomplete or invalid_project,
        }, status=200 if incomplete and not invalid_project else 400)
    selected = form.cleaned_data
    from .services.panel_results import panel_results
    results_rows, summary = panel_results(selected["project"], selected["panel"],
        owner=result_owner(request, selected["project"]), reference=selected["reference"])
    paginator = Paginator(results_rows, PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page", 1))
    filter_query = _filter_query(form, page.number)
    rows = []
    for row in page.object_list:
        status, inspection = row["status"], row["inspection"]
        url = _review_url(inspection.id, filter_query)
        if row["key"]:
            url += ("&" if "?" in url else "?") + urlencode({"device": row["key"]})
        rows.append({**row, "tone": tone(status), "label": readable(status),
                     "url": url})
    return render(request, "webapp/inspection_results.html", {
        "active_page": "results", "form": form, "rows": rows, "page": page, "summary": summary,
        "panel_label": readable(summary["status"]), "panel_tone": tone(summary["status"]),
        "selected_project": selected["project"], "selected_reference": selected["reference"], "selected_panel": selected["panel"],
        "previous_query": _filter_query(form, page.previous_page_number()) if page.has_previous() else "",
        "next_query": _filter_query(form, page.next_page_number()) if page.has_next() else "",
    })


@require_GET
def result_options(request, project_id):
    from django.http import JsonResponse
    from .models import GoldenReference
    project = get_object_or_404(result_projects(request), pk=project_id)
    scope = inspection_scope(project, result_owner(request, project))
    panels = list(scope.order_by("panel_id").values_list("panel_id", flat=True).distinct())
    panel = request.GET.get("panel", "")
    refs = GoldenReference.objects.filter(project=project, id__in=scope.filter(panel_id=panel).values("golden_reference_id")) if panel in panels else GoldenReference.objects.none()
    response = JsonResponse({"panels": panels, "references": [
        {"id": str(ref.id), "name": ref.registered_name} for ref in refs.order_by("device_class", "id")]})
    response["Cache-Control"] = "private, no-store"
    return response


def _inspection(inspection_id):
    return get_object_or_404(Inspection.objects.select_related("golden_reference__project", "current_comparison", "source_draft"), pk=inspection_id)


def _selected_report(inspection, revision, *, verify_file=True):
    if revision:
        try:
            revision = UUID(revision)
        except (ValueError, TypeError, AttributeError):
            raise Http404("Invalid comparison revision.")
        record = get_object_or_404(ComparisonResult, pk=revision, inspection=inspection,
                                  golden_reference=inspection.golden_reference)
    else:
        record = inspection.current_comparison
    current = bool(record and record.id == inspection.current_comparison_id)
    report, problem = load_report(inspection, record, current=current, verify_file=verify_file)
    if not record and inspection.comparison_status == PENDING:
        problem = None
    return record, report, problem, current


def _back_query(request, inspection):
    if request.GET.get("history") == "1":
        return urlencode({"history": "1", **({"device_history": "1"} if request.GET.get("device_history") == "1" else {}),
                          **navigation_params(request.GET)})
    form = _filters(request.GET, default_project=inspection.project, default_panel=inspection.panel_id, request=request)
    if not form.is_valid() or form.cleaned_data["project"].id != inspection.project.id:
        form = _filters({}, default_project=inspection.project, default_panel=inspection.panel_id, request=request)
    page = request.GET.get("page", "")
    return _filter_query(form, int(page) if page.isascii() and page.isdigit() and len(page) < 8 and int(page) > 0 else None)


@require_GET
def inspection_review(request, inspection_id):
    inspection = _inspection(inspection_id)
    history = request.GET.get("history") == "1"
    record, report, problem, current = _selected_report(inspection, request.GET.get("revision"), verify_file=not history)
    policy_stale = bool(current and report and not history and not record_policy_current(record))
    images, image_problems = review_images(inspection, report)
    reference_perception = inspection.golden_reference.metadata.get("perception")
    hierarchical = is_hierarchical(reference_perception) or is_hierarchical(inspection.perception)
    hierarchical_evidence = None
    if hierarchical and "reference" in images and "inspection" in images:
        try:
            ref = inspection.golden_reference
            if is_hierarchical(reference_perception):
                validate_reviewed(ref.original_metadata, reference_perception, ref.metadata.get("corrections", []))
            else:
                parse_perception(reference_perception)
            validate_reviewed(inspection.original_perception, inspection.perception, inspection.corrections)
            hierarchical_evidence = {"reference": reference_perception, "inspection": inspection.perception}
        except (ValueError, TypeError, KeyError):
            pass
    query = _back_query(request, inspection)
    presentation = report_presentation(None if policy_stale else report)
    from hierarchical_comparison import HierarchicalComparisonResult
    phase4_report = isinstance(report, HierarchicalComparisonResult) and not policy_stale
    selected_device = None
    display_devices = list(report.devices) if phase4_report else []
    device_key = request.GET.get("device")
    if device_key:
        if not phase4_report:
            raise Http404("Device comparison is unavailable.")
        selected_device = next((d for d in display_devices if
            (d.reference_device_key or d.inspection_device_obs_id or d.reference_device_obs_id) == device_key), None)
        if selected_device is None:
            raise Http404("Device comparison is unavailable.")
        display_devices = [selected_device]
        ids = set(selected_device.finding_ids) | set(selected_device.label.finding_ids)
        wiring = presentation.get("wiring")
        if wiring:
            wiring["devices"] = [d for d in wiring["devices"] if d["device_key"] == device_key]
            if not wiring["devices"]:
                presentation["wiring"] = None
        for w in getattr(report, "wiring", []):
            if w.reference_device_key == device_key:
                ids.update(i for row in (w.upper, w.lower) for i in row.finding_ids)
        presentation["issues"] = [i for i in presentation["issues"] if i["record"].issue_id in ids]
        presentation["issue_categories"] = {i["category"] for i in presentation["issues"]}
        from comparison_engine.localization import display_geometry
        from types import SimpleNamespace
        visible = {"reference": [], "inspection": []}
        for role, box in (("reference", selected_device.expected_box_px),
                          ("inspection", selected_device.observed_box_px or selected_device.projected_expected_box_px)):
            if box and (geometry := display_geometry(SimpleNamespace(box_px=box))):
                visible[role].append(geometry)
        for w in getattr(report, "wiring", []):
            if w.reference_device_key == device_key:
                for row in (w.upper, w.lower):
                    for f in row.ferrules:
                        box = f.observed_box_px or f.projected_expected_box_px
                        if box and (geometry := display_geometry(SimpleNamespace(box_px=box))):
                            visible["inspection"].append(geometry)
        for role in visible:
            presentation["boxes"][role] = [b for b in presentation["boxes"][role] if
                ids.intersection(b["ids"].split()) or any(all(b[k] == v for k, v in g.items()) for g in visible[role])]
    image_urls = {}
    viewers = []
    for role in ("reference", "inspection"):
        url = reverse("webapp:inspection_review_image", args=[inspection.id, role])
        if role in images:
            image_urls[role] = url + (f"?revision={record.id}" if report and record else "")
            if history:
                image_urls[role] += ("&" if "?" in image_urls[role] else "?") + "history=1"
        source_record = inspection.golden_reference if role == "reference" else inspection
        hashes = source_record.metadata.get("image_hashes") or {}
        source_hash = hashes.get("source_sha256") if isinstance(hashes, dict) else None
        original_url = image_urls.get(role, "")
        if original_url and source_hash:
            original_url += ("&" if "?" in original_url else "?") + "original=1"
        viewers.append({"role": role, "label": "Golden Reference" if role == "reference" else "Inspected device",
                        "image": images.get(role), "url": image_urls.get(role), "original_url": original_url if source_hash else "",
                        "boxes": presentation["boxes"][role],
                        "problem": image_problems.get(role)})
    attempts = Inspection.objects.filter(golden_reference=inspection.golden_reference, panel_id=inspection.panel_id).order_by("-attempt_number")
    can_review = projects_for(request, "review").filter(pk=inspection.project.id).exists()
    if not can_review:
        attempts = attempts.filter(pk__in=inspection_scope(inspection.project, request.user).values("pk"))
    more_attempts = attempts.count() > 50
    attempts = attempts[:50]
    attempt_headers, invalid = _current_headers(attempts)
    invalid = set(invalid)
    attempt_links = [{"number": a.attempt_number, "id": a.id,
                      "status": ("ERROR" if a.id in invalid else RECOMPARISON
                                 if a.id in attempt_headers and not current_policy(attempt_headers[a.id]) else a.comparison_status),
                      "url": _review_url(a.id, query)} for a in attempts.only("id", "attempt_number", "comparison_status")]
    for attempt in attempt_links:
        attempt["status_label"] = readable(attempt["status"])
    revisions = list(ComparisonResult.objects.filter(inspection=inspection, golden_reference=inspection.golden_reference)
                     .order_by("-revision").values("id", "revision", "status", "created_at"))
    for item in revisions:
        item["url"] = _review_url(inspection.id, query, item["id"])
    status = selected_device.verdict.value if selected_device else report.status.value if report else ("ERROR" if problem else PENDING)
    if policy_stale:
        display_status = RECOMPARISON
    elif image_problems and report:
        display_status = "ERROR"
    else:
        display_status = status
    retry = policy_stale or (current and (inspection.comparison_status == "ERROR" or bool(problem))) or (
        not inspection.current_comparison_id and inspection.comparison_status in (PENDING, "ERROR")) or (
        bool(problem) and not current and not inspection.current_comparison_id)
    return render(request, "webapp/inspection_review.html", {
        "active_page": "history" if history else "results", "inspection": inspection, "record": record, "report": report,
        "report_problem": problem, "current": current, "images": images, "image_problems": image_problems,
        "image_urls": image_urls, "viewers": viewers, "presentation": presentation, "status": display_status,
        "hierarchical": hierarchical, "hierarchical_evidence": hierarchical_evidence,
        "phase4_report": phase4_report,
        "selected_device": selected_device, "display_devices": display_devices,
        "defect_count": sum(i["category"] == "defect" for i in presentation["issues"]),
        "policy_stale": policy_stale,
        "status_label": readable(display_status), "status_tone": tone(display_status),
        "back_query": query, "attempt_links": attempt_links, "more_attempts": more_attempts, "revisions": revisions,
        "retry_allowed": can_review and not history and retry and not _active_claim(inspection), "claim_active": _active_claim(inspection),
        "archived": inspection.project.is_archived,
        "history_back": (folder_url(inspection.project.id, inspection.golden_reference_id)
                         if request.GET.get("device_history") == "1" else
                         folder_url(inspection.project.id, inspection.golden_reference_id, "comparisons", request.GET)) if history else "",
        "export_state": comparison_export_state(inspection.golden_reference, record) if history and report and record else "",
    })


@require_GET
def inspection_review_image(request, inspection_id, role):
    if role not in ("reference", "inspection"):
        raise Http404
    inspection = _inspection(inspection_id)
    revision = request.GET.get("revision")
    record, report, problem, _ = _selected_report(inspection, revision, verify_file=request.GET.get("history") != "1")
    if revision and problem:
        return HttpResponseBadRequest("Comparison evidence is unavailable.")
    images, _ = review_images(inspection, report, roles=(role,))
    if role not in images:
        return HttpResponse("Canonical image evidence is unavailable.", status=409, content_type="text/plain")
    image = images[role]
    if request.GET.get("original") == "1":
        from .services.history import HistoryError, file_spec, open_verified
        source_record = inspection.golden_reference if role == "reference" else inspection
        try:
            spec = file_spec(inspection.golden_reference, source_record, role, "source")
            stream, content_type = open_verified(spec)
        except HistoryError as exc:
            return HttpResponse("Original image evidence is unavailable or failed integrity checks.",
                                status=404 if exc.state == "missing" else 409, content_type="text/plain")
        response = FileResponse(stream, content_type=content_type)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    if request.GET.get("annotation") == "1" and role == "inspection":
        from hierarchical_comparison import HierarchicalComparisonResult, render_comparison
        if record and not record_policy_current(record) and request.GET.get("history") != "1":
            return HttpResponse("Recompare stored evidence with the current policy.", status=409)
        if not isinstance(report, HierarchicalComparisonResult) or report.status.value == "ERROR":
            return HttpResponseBadRequest("A valid hierarchical comparison is required.")
        if record and record.annotation_path:
            from .services.comparison import _contained, _read, _sha, validate_reference_integrity
            from comparison_engine.exceptions import EvidenceError
            try:
                folder = validate_reference_integrity(inspection.golden_reference).class_folder
                data = _read(_contained(folder, record.annotation_path), "Comparison annotation")
                if _sha(data) != record.annotation_sha256:
                    raise ValueError
            except (EvidenceError, ValueError):
                return HttpResponse("Comparison annotation failed integrity checks.", status=409)
        else:
            import cv2
            ok, encoded = cv2.imencode(".png", render_comparison(report, image.data))
            if not ok:
                return HttpResponse("Annotation could not be generated.", status=500)
            data = encoded.tobytes()
        response = HttpResponse(data, content_type="image/png")
        response["Cache-Control"] = "private, no-store"
        return response
    response = HttpResponse(image.data, content_type=image.content_type)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def retired_absence_review(request, inspection_id):
    return HttpResponse("Manual absence confirmation is no longer available.", status=410)


@require_POST
def retry_comparison(request, inspection_id):
    if request.GET.get("history") == "1":
        return HttpResponse("Historical review is read-only.", status=403)
    inspection = _inspection(inspection_id)
    if inspection.project.is_archived:
        return HttpResponse("Archived projects are read-only.", status=403)
    record, report, problem, _ = _selected_report(inspection, None)
    stale = bool(report and not record_policy_current(record))
    if _active_claim(inspection):
        messages.warning(request, "Comparison is already running.")
    elif not (inspection.comparison_status in (PENDING, "ERROR") or problem or stale):
        return HttpResponse("Only pending or unavailable comparisons can be retried here.", status=409)
    else:
        try:
            result = compare_inspection(inspection.id)
            messages.info(request, f"Comparison finished with status {result.status.value}.")
        except ComparisonPersistenceError:
            messages.warning(request, "Comparison could not be saved. The inspection remains available for retry.")
    return redirect(_review_url(inspection.id, _back_query(request, inspection)))
