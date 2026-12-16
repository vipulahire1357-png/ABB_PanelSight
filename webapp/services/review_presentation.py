"""Translate Phase 4 records into display data without comparing observations again."""
from collections import defaultdict

from comparison_engine.localization import display_geometry
from comparison_engine.schemas import OBSERVED_DEFECT_STATUSES, POSITION_DEFECT_STATUSES

ISSUE_NAMES = {
    "WRONG_DEVICE_TYPE": "Wrong device type", "WRONG_DEVICE_ID": "Wrong device ID",
    "WRONG_FERRULE_ID": "Incorrect ferrule label", "WRONG_FERRULE_POSITION": "Incorrect ferrule position",
    "SWAPPED_FERRULES": "Swapped ferrules", "MISSING_FERRULE": "Missing ferrule",
    "EXTRA_FERRULE": "Unexpected extra ferrule", "SUSPECTED_MISSING_FERRULE": "Suspected missing ferrule",
    "SUSPECTED_EXTRA_FERRULE": "Suspected extra ferrule", "UNREADABLE_FERRULE_ID": "Unreadable ferrule ID",
    "UNREADABLE_DEVICE_ID": "Unreadable device ID", "UNRELIABLE_ALIGNMENT": "Unreliable alignment",
}


def readable(code):
    return ISSUE_NAMES.get(code, code.replace("_", " ").capitalize()) if code else "Unavailable"


def tone(status):
    if status == "PASS":
        return "pass"
    if status == "FAIL":
        return "defect"
    if status in ("ERROR", "PENDING_COMPARISON"):
        return "operational"
    if status == "REVIEW":
        return "review"
    return "review"


def _field_tone(status):
    if status == "MATCH":
        return "pass"
    if status in POSITION_DEFECT_STATUSES or status in OBSERVED_DEFECT_STATUSES or status in ("WRONG_DEVICE_TYPE", "WRONG_DEVICE_ID"):
        return "defect"
    return "review"


def report_presentation(report):
    if report is None:
        return {"issues": [], "device_fields": [], "upper": [], "lower": [], "observations": [],
                "boxes": {"reference": [], "inspection": []}}
    issues = [*report.defects, *report.review_issues, *report.errors]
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
        return {"record": record, "label": label, "tone": _field_tone(record.status),
                "status_label": readable(record.status), "issue_ids": expanded(ids),
                "expected": getattr(record, "expected", getattr(record, "expected_label", None)),
                "observed": getattr(record, "observed", getattr(record, "observed_label", None))}

    boxes = {"reference": {}, "inspection": {}}
    categories = {i.issue_id: i.category for i in issues}
    for item in report.localization:
        geometry = display_geometry(item)
        if not geometry:
            continue
        key = tuple(item.box_px)
        group = boxes[item.image_role].setdefault(key, {
            **geometry,
            "source": item.geometry_source, "tone": item.color_role, "style": item.line_style,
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
    for role in boxes:
        boxes[role] = [{**b, "ids": expanded(b["ids"]), "categories": " ".join(sorted(b["categories"])),
                        "label": ", ".join(sorted(b["labels"])),
                        "mixed": role == "inspection" and {"defect", "review"} <= b["categories"],
                        "source_label": {"observed": "Observed location", "projected_expected": "Projected expected position",
                                         "reference_expected": "Reference context"}[b["source"]]}
                       for b in boxes[role].values()]

    localized = {i.issue_id for i in report.localization if i.image_role == "inspection"}
    any_location = {i.issue_id for i in report.localization}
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

    issue_rows = [{"record": i, "name": readable(i.code), "tone": "defect" if i.category == "defect" else "review",
                   "ids": expanded([i.issue_id]), "located": i.issue_id in localized,
                   "has_location": i.issue_id in any_location,
                   "affected_positions": affected_positions(i),
                   "location_note": i.localization_unavailable_reason or "No reliable inspection location is available."}
                  for i in issues]
    fields = [row(f, label) for label, f in (("Device name", report.device), ("Device ID", report.device_id)) if f]
    def positions(records, prefix):
        return [row(p, f"{prefix}{p.position_index:02d}") for p in records]
    observations = [row(o, o.row.capitalize()) for o in [*report.unmatched_observations, *report.unassigned]]
    return {"issues": issue_rows, "device_fields": fields, "upper": positions(report.upper, "U"),
            "lower": positions(report.lower, "L"), "observations": observations, "boxes": boxes}
