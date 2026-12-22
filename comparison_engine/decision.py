"""Publish single-device evidence using the shared quality policy."""
from inspection_engine.quality_policy import DEFECT_CODES, decision
from .schemas import ComparisonStatus, compute_summary
from .schemas_v3 import ComparisonResultV3


def current_result(result):
    if isinstance(result, ComparisonResultV3):
        return result
    defects, incomplete = [], []
    renamed = {}
    for issue in [*result.defects, *result.review_issues]:
        code = {"WRONG_DEVICE_ID": "WRONG_DEVICE_LABEL", "WRONG_FERRULE_POSITION": "WRONG_FERRULE_ID"}.get(issue.code, issue.code)
        relocation = issue.diagnostics.get("relocation", {}).get("target", {})
        if issue.code == "WRONG_FERRULE_POSITION" and relocation.get("row") and relocation["row"] != issue.row:
            code = "FERRULE_WRONG_ROW"
        if issue.category == "defect" and code in DEFECT_CODES and issue.evidence == "confirmed":
            defects.append(issue.model_copy(update={"code": code}))
            renamed[issue.issue_id] = code
        else:
            incomplete.append(issue.model_copy(update={"code": "INSPECTION_INCOMPLETE", "category": "incomplete",
                "evidence": "uncertain", "diagnostics": {**issue.diagnostics, "diagnostic_code": issue.code}}))
    positive = (result.status == ComparisonStatus.PASS and result.device is not None and result.device.status == "MATCH"
                and result.device_id is not None and result.device_id.status == "MATCH" and len(result.rows) == 2)
    if not (positive or defects or result.errors or incomplete):
        from .schemas import IssueRecord
        incomplete.append(IssueRecord(issue_id="required-evidence-incomplete", code="INSPECTION_INCOMPLETE",
            category="incomplete", evidence="uncertain", message="Required evidence could not be matched."))
    status = ComparisonStatus(decision(error=bool(result.errors), defect=bool(defects), complete=positive and not incomplete))
    data = {name: getattr(result, name) for name in type(result).model_fields}
    data.update(schema_version="panelsight.comparison.v3", algorithm_version="panelsight.comparison.algorithm.3.0.0",
                status=status, defects=defects, review_issues=[], incomplete_issues=incomplete,
                localization=[i.model_copy(update={"code": renamed[i.issue_id]}) for i in result.localization if i.issue_id in renamed])
    data["status_reason"] = {ComparisonStatus.PASS: "MATCH: all required observations matched.",
        ComparisonStatus.FAIL: f"DEFECT: {len(defects)} confirmed defect(s).",
        ComparisonStatus.INCOMPLETE: "Required evidence could not be matched. Recapture or reprocess the crop.",
        ComparisonStatus.ERROR: result.status_reason}[status]
    data["summary"] = compute_summary(ComparisonResultV3.model_construct(**data))
    return ComparisonResultV3.model_validate(data)
