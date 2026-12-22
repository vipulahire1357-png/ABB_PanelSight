"""Translate Phase 4 records into display data without comparing observations again."""
from collections import defaultdict

from comparison_engine.localization import display_geometry
from comparison_engine.schemas import OBSERVED_DEFECT_STATUSES, POSITION_DEFECT_STATUSES
from inspection_engine.issue_policy import is_technical, operator_finding

ISSUE_NAMES = {
    "WRONG_DEVICE_LABEL": "Wrong device label", "SWAPPED_DEVICE_LABELS": "Swapped device labels",
    "MISSING_DEVICE_LABEL": "Missing device label", "MISSING_DEVICE": "Missing device", "EXTRA_DEVICE": "Extra device",
    "FERRULE_WRONG_DEVICE": "Ferrule on the wrong device", "FERRULE_WRONG_ROW": "Ferrule on the wrong row",
    "WRONG_TERMINAL_POSITION": "Incorrect terminal position",
    "WRONG_DEVICE_TYPE": "Wrong device type", "WRONG_DEVICE_ID": "Wrong device ID",
    "WRONG_FERRULE_ID": "Incorrect ferrule label", "WRONG_FERRULE_POSITION": "Incorrect ferrule position",
    "SWAPPED_FERRULES": "Swapped ferrules", "MISSING_FERRULE": "Missing ferrule",
    "EXTRA_FERRULE": "Unexpected extra ferrule", "SUSPECTED_MISSING_FERRULE": "Suspected missing ferrule",
    "SUSPECTED_EXTRA_FERRULE": "Suspected extra ferrule", "UNREADABLE_FERRULE_ID": "Unreadable ferrule ID",
    "UNREADABLE_DEVICE_ID": "Unreadable device ID", "UNRELIABLE_ALIGNMENT": "Unreliable alignment",
}


def readable(code):
    if code in {"ERROR", "REPORT_UNAVAILABLE", "PENDING_COMPARISON", "RECOMPARISON_REQUIRED", "INCOMPLETE", "REVIEW"}:
        return {"ERROR": "Retry", "PENDING_COMPARISON": "Processing", "RECOMPARISON_REQUIRED": "Recomparison required",
                "REPORT_UNAVAILABLE": "Report unavailable",
                "INCOMPLETE": "Recapture required", "REVIEW": "Historical incomplete inspection"}[code]
    if code in {"PASS", "MATCH"}:
        return "MATCH"
    if code in {"FAIL", "MISMATCH"}:
        return "DEFECT"
    if code in {"REVIEW", "INCOMPLETE"}:
        return "Incomplete inspection"
    return ISSUE_NAMES.get(code, code.replace("_", " ").capitalize()) if code else "Unavailable"


def tone(status):
    if status == "PASS":
        return "pass"
    if status == "FAIL":
        return "defect"
    if status in ("ERROR", "PENDING_COMPARISON", "RECOMPARISON_REQUIRED", "REVIEW", "INCOMPLETE"):
        return "operational"
    return "operational"


def _field_tone(status):
    if status == "MATCH":
        return "pass"
    if status in POSITION_DEFECT_STATUSES or status in OBSERVED_DEFECT_STATUSES or status in ("WRONG_DEVICE_TYPE", "WRONG_DEVICE_ID"):
        return "defect"
    return "neutral"


def report_presentation(report):
    if report is None:
        return {"issues": [], "issue_categories": set(), "device_fields": [], "upper": [], "lower": [], "observations": [],
                "boxes": {"reference": [], "inspection": []}}
    from hierarchical_comparison import HierarchicalComparisonResult
    if isinstance(report, HierarchicalComparisonResult):
        return hierarchical_presentation(report)
    issues = [i for i in [*report.defects, *getattr(report, "incomplete_issues", []), *report.review_issues, *report.errors]
              if operator_finding(i)]
    expected_links = defaultdict(set)
    observed_links = defaultdict(set)
    related = defaultdict(set)
    for issue in issues:
        if issue.expected_obs_id:
            expected_links[issue.expected_obs_id].add(issue.issue_id)
        for obs in [issue.observed_obs_id, *issue.related_obs_ids]:
            if obs:
                observed_links[obs].add(issue.issue_id)
        for other in issue.related_issue_ids:
            related[issue.issue_id].add(other)
            related[other].add(issue.issue_id)
    for item in report.localization:
        if item.issue_id not in {i.issue_id for i in issues}:
            continue
        if item.obs_id:
            (expected_links if item.image_role == "reference" or item.geometry_source == "projected_expected"
             else observed_links)[item.obs_id].add(item.issue_id)

    def expanded(ids):
        found = set(ids)
        for issue_id in tuple(found):
            found.update(related[issue_id])
        return " ".join(sorted(found))

    def row(record, label=None):
        ids = set(record.issue_ids)
        ids.update(expected_links.get(getattr(record, "expected_obs_id", None), ()))
        ids.update(observed_links.get(getattr(record, "observed_obs_id", None), ()))
        return {"record": record, "label": label, "tone": "neutral" if is_technical(record.status) else _field_tone(record.status),
                "status_label": "MATCH" if record.status == "MATCH" else "DEFECT" if _field_tone(record.status) == "defect" else "Incomplete", "issue_ids": expanded(ids),
                "expected": getattr(record, "expected", getattr(record, "expected_label", None)),
                "observed": getattr(record, "observed", getattr(record, "observed_label", None))}

    boxes = {"reference": {}, "inspection": {}}
    categories = {i.issue_id: i.category for i in issues}
    for item in report.localization:
        if item.issue_id not in categories or categories[item.issue_id] != "defect":
            continue
        geometry = display_geometry(item)
        if not geometry:
            continue
        key = tuple(item.box_px)
        group = boxes[item.image_role].setdefault(key, {
            **geometry,
            "source": item.geometry_source, "tone": "defect", "style": item.line_style,
            "ids": set(), "categories": set(), "labels": set(),
        })
        group["ids"].add(item.issue_id)
        group["categories"].add(categories.get(item.issue_id, "review"))
        if item.label:
            group["labels"].add(item.label)
        if item.image_role == "inspection" and item.color_role == "defect":
            group["tone"] = "defect"
        if item.geometry_source == "observed":
            group["source"], group["style"] = "observed", "solid"
    from types import SimpleNamespace
    for record in [report.device, report.device_id, *report.upper, *report.lower]:
        if not record or record.status != "MATCH":
            continue
        for role, field in (("reference", "expected_box_px"), ("inspection", "observed_box_px")):
            box = getattr(record, field, None)
            geometry = display_geometry(SimpleNamespace(box_px=box or []))
            if not geometry:
                continue
            boxes[role].setdefault(tuple(box), {**geometry, "source": "reference_expected" if role == "reference" else "observed",
                "tone": "pass", "style": "solid", "ids": set(), "categories": {"pass"}, "labels": {"MATCH"}})
    for role in boxes:
        boxes[role] = [{**b, "ids": expanded(b["ids"]), "categories": " ".join(sorted(b["categories"])),
                        "label": ", ".join(sorted(b["labels"])),
                        "mixed": role == "inspection" and {"defect", "review"} <= b["categories"],
                        "source_label": {"observed": "Observed location", "projected_expected": "Projected expected position",
                                         "reference_expected": "Reference context"}[b["source"]]}
                       for b in boxes[role].values()]

    localized = {i.issue_id for i in report.localization if i.image_role == "inspection" and i.issue_id in categories}
    any_location = {i.issue_id for i in report.localization if i.issue_id in categories}
    by_id = {i.issue_id: i for i in issues}

    def affected_positions(issue):
        positions = set()
        members = issue.diagnostics.get("members", [])
        for member in members if isinstance(members, list) else []:
            if isinstance(member, dict):
                row, index = member.get("row"), member.get("position_index")
                if row in ("upper", "lower") and type(index) is int and index > 0:
                    positions.add((row, index))
        for related_id in issue.related_issue_ids:
            other = by_id.get(related_id)
            if other and other.row in ("upper", "lower") and other.position_index:
                positions.add((other.row, other.position_index))
        return ", ".join(f"{row.title()} {index:02d}" for row, index in sorted(positions))

    issue_rows = [{"record": i, "category": "incomplete" if i.category == "review" else i.category,
                   "name": readable(i.code), "tone": "defect" if i.category == "defect" else "operational",
                   "ids": expanded([i.issue_id]), "located": i.issue_id in localized,
                   "has_location": i.issue_id in any_location,
                   "affected_positions": affected_positions(i),
                   "location_note": i.localization_unavailable_reason or "No reliable inspection location is available."}
                  for i in issues]
    fields = [row(f, label) for label, f in (("Device name", report.device), ("Device ID", report.device_id)) if f]
    def positions(records, prefix):
        return [row(p, f"{prefix}{p.position_index:02d}") for p in records]
    observations = [row(o, o.row.capitalize()) for o in [*report.unmatched_observations, *report.unassigned]]
    return {"issues": issue_rows, "issue_categories": {"incomplete" if c == "review" else c for c in categories.values()}, "device_fields": fields, "upper": positions(report.upper, "U"),
            "lower": positions(report.lower, "L"), "observations": observations, "boxes": boxes}


def hierarchical_presentation(report):
    import json
    from types import SimpleNamespace
    groups = {"reference": {}, "inspection": {}}
    rows = []
    colors = {"defect": "defect", "review": "operational", "incomplete": "operational", "error": "operational"}
    device_labels = {d.reference_device_obs_id: d.label.expected_text or d.reference_device_key for d in report.devices
                     if d.reference_device_obs_id}
    active_ids = {f.finding_id for f in report.findings if operator_finding(f)}
    def add(role, box, source, tone, finding_id="", label=""):
        if not box or len(box) != 4 or tone not in ("pass", "defect"):
            return
        geometry = display_geometry(SimpleNamespace(box_px=box))
        if not geometry:
            return
        key = (tuple(box), source)
        item = groups[role].setdefault(key, {**geometry, "source": source, "tone": tone,
            "style": "dashed" if source == "projected_expected" else "solid", "ids": set(),
            "categories": set(), "labels": set()})
        if tone == "defect":
            item["tone"] = tone
        if finding_id:
            item["ids"].add(finding_id)
        item["categories"].add(tone)
        if label:
            item["labels"].add(label)
    for f in (f for f in report.findings if f.category == "defect"):
        if f.category == "defect" and f.expected_box_px:
            add("reference", f.expected_box_px, "reference_expected", colors[f.category], f.finding_id, f.code)
        if f.category == "defect" and f.observed_box_px:
            add("inspection", f.observed_box_px, "observed", colors[f.category], f.finding_id, f.code)
        if f.category == "defect" and f.projected_expected_box_px:
            add("inspection", f.projected_expected_box_px, "projected_expected", colors[f.category], f.finding_id, f.code)
        record = SimpleNamespace(category=f.category, message=f.message, code=f.code, row=f.row,
            device_label=device_labels.get(f.reference_device_obs_id),
            position_index=None, expected_label=f.expected_value, observed_label=f.observed_value,
            related_issue_ids=[i for i in f.related_finding_ids if i in active_ids], issue_id=f.finding_id, reason_code=f.reason_code,
            evidence_json=json.dumps(f.supporting_evidence, indent=2, ensure_ascii=False))
        rows.append({"record": record, "category": "incomplete" if f.category == "review" else f.category,
            "name": "Incomplete inspection" if f.category == "review" else readable(f.code), "tone": colors[f.category],
            "ids": " ".join([f.finding_id, *(i for i in f.related_finding_ids if i in active_ids)]), "located": bool(f.observed_box_px or f.projected_expected_box_px),
            "has_location": bool(f.expected_box_px or f.observed_box_px or f.projected_expected_box_px),
            "affected_positions": ", ".join(f.slot_ids),
            "location_note": "No reliable inspection location is available."})
    for d in report.devices:
        tone_name = {"PASS": "pass", "FAIL": "defect"}.get(d.verdict.value, "operational")
        add("reference", d.expected_box_px, "reference_expected", tone_name)
        if d.observed_box_px:
            add("inspection", d.observed_box_px, "observed", tone_name, label=d.reference_device_key or "")
        elif d.projected_expected_box_px:
            add("inspection", d.projected_expected_box_px, "projected_expected", tone_name)
        for row in (d.upper, d.lower):
            if row:
                for slot in row.slots:
                    if slot.verdict.value == "PASS":
                        for obs in slot.observed:
                            add("inspection", obs.box_px, "observed", "pass", label=obs.text or "")
    for device in getattr(report, "wiring", []) or []:
        for row in (device.upper, device.lower):
            for ferrule in row.ferrules:
                if ferrule.status == "MATCH" and ferrule.observed_box_px:
                    add("inspection", ferrule.observed_box_px, "observed", "pass", label=ferrule.observed_text or "")
    boxes = {}
    for role, items in groups.items():
        boxes[role] = [{**item, "ids": " ".join(sorted(item["ids"])),
            "categories": " ".join(sorted(item["categories"])), "label": ", ".join(sorted(item["labels"])),
            "mixed": {"defect", "review"} <= item["categories"],
            "source_label": {"observed": "Observed location", "projected_expected": "Projected expected position",
                             "reference_expected": "Reference context"}[item["source"]]} for item in items.values()]
    from .phase5 import wiring_presentation
    return {"issues": rows, "issue_categories": {"incomplete" if f.category == "review" else f.category for f in report.findings if operator_finding(f)},
            "device_fields": [], "upper": [], "lower": [], "observations": [], "boxes": boxes,
            "wiring": wiring_presentation(report)}
