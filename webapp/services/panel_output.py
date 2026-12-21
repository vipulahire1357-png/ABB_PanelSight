"""Read-only, bounded presentation of persisted panel jobs."""
from __future__ import annotations

import hashlib
import json
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from inspection_engine.v2_labels import label_assessment
from inspection_engine.issue_policy import perception_attention, is_technical

from ..models import Inspection, InspectionDraft, PanelInspectionBatch
from .comparison_policy import POLICY_ALGORITHMS, RECOMPARISON, record_policy_current
from .hierarchy import is_hierarchical, parse_perception

S = InspectionDraft.State
B = PanelInspectionBatch.State
PAGE_SIZE = 20
FILTERS = ("all", "processing", "ready", "attention", "submitted")


def device_summary(draft, result=None):
    p = draft.perception or {}
    ocr_count, warning_count = perception_attention(p)
    stale = bool(result and result.current_comparison_id and not record_policy_current(result.current_comparison))
    if draft.state == S.ERROR:
        priority, label, reason = 0, "Processing Error", draft.last_error or "Processing failed. Retry this device."
    elif draft.state in (S.QUEUED, S.PROCESSING):
        priority, label, reason = 4, "Queued" if draft.state == S.QUEUED else "Processing", ""
    elif stale:
        priority, label, reason = 3, "Recomparison required", "Stored evidence needs comparison with the current policy."
    elif result and result.comparison_status == "FAIL":
        priority, label, reason = 0, "Defect found", "Confirmed comparison defect"
    elif result and result.comparison_status in ("REVIEW", "ERROR"):
        priority, label, reason = 2, "Needs Review", "Comparison requires attention"
    elif result and result.comparison_status == "PASS":
        priority, label, reason = 3, "Passed", ""
    elif ocr_count:
        priority, label, reason = 1, "Needs Review", "Unreadable or ambiguous OCR"
    elif warning_count:
        priority, label, reason = 2, "Needs Review", "Required evidence is occluded or has invalid geometry"
    else:
        priority, label, reason = 3, "Complete", ""
    summary = {
        "id": draft.id, "name": draft.golden_reference.registered_name, "state": draft.state,
        "revision": draft.revision, "label": label, "reason": reason, "priority": priority,
        "warning_count": warning_count, "ocr_count": ocr_count, "error": draft.last_error,
        "result_id": result.id if result else None, "comparison": RECOMPARISON if stale else result.comparison_status if result else "",
        "created_at": draft.created_at, "crop_hash": draft.crop_sha256,
        "has_details": draft.state == S.READY and not result,
    }
    summary["head_version"] = hashlib.sha256(json.dumps(
        [summary[key] for key in ("name", "state", "label", "reason", "warning_count", "error", "result_id")],
        default=str).encode()).hexdigest()
    return summary


def build_queue(request, projects):
    status = request.GET.get("status", "all")
    status = status if status in FILTERS else "all"
    search = request.GET.get("q", "").strip()[:120]
    base = PanelInspectionBatch.objects.filter(session_key=request.session.session_key,
        created_by=request.user if request.user.is_authenticated else None, project__in=projects)
    draft_attention_batches = set()
    for batch_id, perception in InspectionDraft.objects.filter(batch__in=base, state=S.READY).values_list(
            "batch_id", "perception").iterator():
        if any(perception_attention(perception or {})):
            draft_attention_batches.add(batch_id)
    attention_jobs = InspectionDraft.objects.filter(batch_id=OuterRef("pk"), state=S.ERROR)
    comparisons = Inspection.objects.filter(panel_batch_id=OuterRef("pk"))
    current_policy_filter = Q(pk__in=[])
    for schema, algorithm in POLICY_ALGORITHMS.items():
        current_policy_filter |= Q(current_comparison__schema_version=schema, current_comparison__algorithm_version=algorithm)
    stale_comparisons = comparisons.filter(current_comparison_id__isnull=False).exclude(current_policy_filter)
    comparison_errors = comparisons.filter(comparison_status__in=("ERROR", "REVIEW", "FAIL")).filter(
        Q(current_comparison_id__isnull=True) | current_policy_filter)
    pending_comparisons = comparisons.filter(comparison_status=Inspection.ComparisonStatus.PENDING)
    base = base.annotate(has_attention=Exists(attention_jobs) | Q(pk__in=draft_attention_batches), comparison_error=Exists(comparison_errors),
                         comparison_pending=Exists(pending_comparisons), comparison_stale=Exists(stale_comparisons), has_results=Exists(comparisons))
    processing = Q(state__in=[B.QUEUED, B.PROCESSING, B.SUBMITTING]) | Q(state=B.SUBMITTED, comparison_pending=True)
    submitted = Q(state=B.SUBMITTED, comparison_pending=False, comparison_error=False, comparison_stale=False, has_results=True)
    attention = (Q(state=B.ERROR) | (Q(has_attention=True) & ~Q(state=B.SUBMITTED)) |
                 Q(comparison_error=True) | Q(state=B.SUBMITTED, has_results=False))
    totals = base.aggregate(total=Count("id"), processing=Count("id", filter=processing),
                            ready=Count("id", filter=Q(state=B.READY)), submitted=Count("id", filter=submitted))
    query = base
    if search:
        query = query.filter(panel_id__icontains=search)
    if status == "processing":
        query = query.filter(processing)
    elif status == "ready":
        query = query.filter(state=B.READY)
    elif status == "attention":
        query = query.filter(attention)
    elif status == "submitted":
        query = query.filter(submitted)
    page = Paginator(query.select_related("project").order_by("-created_at", "-id"), PAGE_SIZE).get_page(request.GET.get("page"))
    batches = list(page.object_list)
    drafts = InspectionDraft.objects.filter(batch_id__in=[b.id for b in batches]).select_related("golden_reference").only(
        "id", "batch_id", "golden_reference_id", "golden_reference__device_class", "golden_reference__device_name",
        "state", "revision", "perception", "last_error", "created_at", "crop_sha256").order_by("created_at", "id")
    results = {i.source_draft_id: i for i in Inspection.objects.filter(panel_batch_id__in=[b.id for b in batches]).select_related("current_comparison").only(
        "id", "source_draft_id", "panel_batch_id", "comparison_status", "current_comparison_id",
        "current_comparison__schema_version", "current_comparison__algorithm_version")}
    devices_by_batch = {}
    for draft in drafts:
        devices_by_batch.setdefault(draft.batch_id, []).append(device_summary(draft, results.get(draft.id)))
    rows = []
    for batch in batches:
        devices = devices_by_batch.get(batch.id, [])
        devices.sort(key=lambda d: (d["priority"], d["created_at"], str(d["id"])))
        counts = {"total": len(devices), "processed": sum(d["state"] in (S.READY, S.ERROR, S.SUBMITTED) for d in devices),
                  "complete": sum(d["priority"] == 3 for d in devices), "review": sum(d["priority"] in (1, 2) for d in devices),
                  "failed": sum(d["priority"] == 0 for d in devices),
                  "pending_comparisons": sum(d["comparison"] == Inspection.ComparisonStatus.PENDING for d in devices),
                  "comparison_errors": sum(d["comparison"] == Inspection.ComparisonStatus.ERROR for d in devices)}
        if batch.state == B.SUBMITTED:
            label = ("Comparing" if counts["pending_comparisons"] else "Recomparison required"
                     if any(d["comparison"] == RECOMPARISON for d in devices) else "Comparison Attention Required"
                     if counts["comparison_errors"] or any(d["comparison"] in ("REVIEW", "FAIL") for d in devices) or not devices else "Submitted")
        else:
            label = {B.QUEUED: "Queued", B.PROCESSING: "Processing", B.READY: "Ready for Comparison",
                     B.ERROR: "Attention Required", B.SUBMITTING: "Submitting"}.get(batch.state, "Attention Required")
        results_url = reverse("webapp:inspection_results") + "?" + urlencode(
            {"project": str(batch.project_id), "panel": batch.panel_id, "attempts": "all"})
        rows.append({"batch": batch, "attempt_id": str(batch.id)[:8], "devices": devices, "counts": counts, "label": label,
                     "percent": round(100 * counts["processed"] / counts["total"]) if counts["total"] else 0,
                     "processing": batch.state in (B.QUEUED, B.PROCESSING, B.SUBMITTING),
                     "results_url": results_url})
    signature_data = [totals, status, search, page.number, page.paginator.num_pages, [
        [str(r["batch"].id), r["label"], r["counts"], [
            [str(d["id"]), d["state"], d["revision"], d["head_version"],
             str(d["result_id"]), d["comparison"]] for d in r["devices"]]] for r in rows]]
    signature = hashlib.sha256(json.dumps(signature_data, sort_keys=True, default=str).encode()).hexdigest()
    return {"panel_rows": rows, "queue_totals": totals, "queue_page": page, "queue_status": status,
            "queue_search": search, "queue_signature": signature}


def review_data(draft):
    """Build display geometry from validated, canonical pixel coordinates."""
    p = draft.perception or {}
    image = p.get("image") or {}
    width, height = image.get("original_width", 0), image.get("original_height", 0)
    rows, boxes, label_findings = [], [], []
    hierarchical = is_hierarchical(p)
    if hierarchical:
        result = parse_perception(p)
        for device in [*result.devices, *result.partial_devices]:
            assessment = label_assessment(device, partial=device in result.partial_devices)
            if assessment:
                label_findings.append({"device": device.obs_id, "missing": assessment == "missing"})
        groups = []
        for d in [*p.get("devices", []), *p.get("partial_devices", [])]:
            body = {**d["device"], "obs_id": d["obs_id"], "text": d["device_type"], "status": "ok"}
            groups.extend([(d["obs_id"], "Device", body), (d["obs_id"], "Device ID", d["device_id"])])
            groups.extend((d["obs_id"], label, obs) for key, label in (
                ("upper", "Upper ferrule"), ("lower", "Lower ferrule"), ("unassigned", "Uncertain row"))
                for obs in d.get(key, []))
        groups.extend(("Unassigned", "Unassigned", obs) for obs in p.get("unassigned", []))
    else:
        groups = [("", "Device", p.get("device")), ("", "Device ID", p.get("device_id"))]
        groups += [("", label, obs) for key, label in (("upper", "Upper ferrule"), ("lower", "Lower ferrule"),
                                                      ("unassigned", "Unassigned")) for obs in p.get(key, [])]
    for device_group, group, obs in groups:
        if not obs or not obs.get("obs_id"):
            continue
        box = obs.get("box_px")
        valid = (obs.get("box_valid") and isinstance(box, list) and len(box) == 4
                 and all(type(v) is int for v in box) and 0 <= box[0] < box[2] <= width
                 and 0 <= box[1] < box[3] <= height)
        status = obs.get("status", "ok")
        display_status = ("Readable" if status == "ok" and group != "Device" else
                          "Visible" if status == "ok" else status.replace("_", " ").capitalize())
        row = {"id": obs["obs_id"], "group": group, "device_group": device_group,
               "text": (obs.get("text") if hierarchical else draft.golden_reference.registered_name) if group == "Device"
               else obs.get("text"), "status": status, "display_status": display_status,
               "box": box if valid else None, "editable": group != "Device" and (not hierarchical or valid)}
        rows.append(row)
        if valid:
            boxes.append({**row, "x": box[0], "y": box[1], "width": box[2] - box[0], "height": box[3] - box[1]})
    return {"draft": draft, "hierarchical": hierarchical, "label_findings": label_findings,
            "observations": rows, "boxes": boxes, "image_width": width, "image_height": height,
            "warnings": [i for i in p.get("issues", []) if not is_technical(i.get("code", "")) and
                         i.get("code") in ("UNREADABLE_LABEL", "UNREADABLE_FERRULE", "INVALID_BOX", "MISSING_BOX")],
            "model_warnings": [], "image_warnings": []}
