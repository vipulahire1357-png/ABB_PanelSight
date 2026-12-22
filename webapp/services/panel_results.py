"""Select one physical panel submission and prepare operator-facing device results."""
import hashlib

from inspection_engine.quality_policy import panel_decision
from hierarchical_comparison.schemas import HierarchicalComparisonResult
from .comparison_policy import RECOMPARISON, current_policy
from .review import _current_headers, inspection_scope, load_report


def device_anchor(key):
    return "device-" + hashlib.sha256(str(key).encode()).hexdigest()[:16]


def current_panel_scope(project, panel, owner=None):
    scope = inspection_scope(project, owner).filter(panel_id=panel)
    batch = (scope.order_by("-submitted_at", "-id").values_list("panel_batch_id", flat=True).first())
    if batch:
        return scope.filter(panel_batch=batch)
    from django.db.models import Exists, OuterRef
    newer = scope.filter(panel_batch__isnull=True, golden_reference_id=OuterRef("golden_reference_id"),
                         attempt_number__gt=OuterRef("attempt_number"))
    return scope.filter(panel_batch__isnull=True).annotate(newer=Exists(newer)).filter(newer=False)


def batch_completion_state(scope):
    """A partially published batch cannot establish a panel match."""
    from ..models import PanelInspectionBatch
    batch_id = scope.values_list("panel_batch_id", flat=True).first()
    if not batch_id:
        return None
    batch = PanelInspectionBatch.objects.get(pk=batch_id)
    if batch.state == PanelInspectionBatch.State.ERROR:
        return "ERROR"
    if (batch.state != PanelInspectionBatch.State.SUBMITTED or
            batch.devices.exclude(inspection__in=scope).exists() or
            scope.exclude(source_draft__batch_id=batch_id).exists()):
        return "PENDING_COMPARISON"
    return None


def panel_results(project, panel, owner=None, reference=None):
    scope = current_panel_scope(project, panel, owner)
    headers, invalid = _current_headers(scope.exclude(current_comparison_id__isnull=True))
    rows, states, total_defects = [], [], 0
    if batch_state := batch_completion_state(scope):
        states.append(batch_state)
    for inspection in scope.select_related("golden_reference", "current_comparison", "source_draft", "golden_reference__project"):
        header = headers.get(inspection.id)
        status = ("REPORT_UNAVAILABLE" if inspection.id in invalid or not header and inspection.comparison_status != "PENDING_COMPARISON"
                  else RECOMPARISON if header and not current_policy(header) else inspection.comparison_status)
        states.append(status)
        report = None
        if header and current_policy(header):
            report, _ = load_report(inspection, inspection.current_comparison, current=True, verify_file=False)
        if report:
            total_defects += header["defects"]
        if isinstance(report, HierarchicalComparisonResult) and report.devices:
            defects = {f.finding_id for f in report.findings if f.category == "defect"}
            wiring = {w.reference_device_key: w for w in getattr(report, "wiring", [])}
            for d in report.devices:
                ids = set(d.finding_ids) | set(d.label.finding_ids)
                w = wiring.get(d.reference_device_key)
                if w:
                    ids.update(i for r in (w.upper, w.lower) for i in r.finding_ids)
                key = d.reference_device_key or d.inspection_device_obs_id or d.reference_device_obs_id
                rows.append({"inspection": inspection, "reference": inspection.golden_reference, "key": key,
                    "anchor": device_anchor(key), "name": (d.expected_device_type or d.observed_device_type or "Device").replace("_", " ").title(),
                    "device_id": d.label.expected_text or d.label.observed_text or "Unavailable",
                    "defects": len(ids & defects), "status": d.verdict.value})
        else:
            rows.append({"inspection": inspection, "reference": inspection.golden_reference, "key": None, "anchor": "",
                "name": inspection.golden_reference.registered_name, "device_id": inspection.device_id or "Unavailable",
                "defects": header["defects"] if report else None, "status": status})
    summary = {"status": panel_decision(states), "matched": sum(r["status"] == "PASS" for r in rows),
               "defective": sum(r["status"] == "FAIL" for r in rows), "defects": total_defects}
    if reference:
        rows = [r for r in rows if r["reference"].id == reference.id]
    rows.sort(key=lambda r: (0 if r["status"] == "FAIL" else 1 if r["status"] != "PASS" else 2,
                             r["name"], r["device_id"], str(r["inspection"].id)))
    return rows, summary
