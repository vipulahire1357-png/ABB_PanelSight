"""Publish single-device comparisons using the current classification contract."""
from .schemas import ComparisonStatus, compute_summary
from .schemas_v2 import ComparisonResultV2


def current_result(result):
    defects, incomplete = [], []
    for issue in [*result.defects, *result.review_issues]:
        if issue.category == "defect" and issue.code != "WRONG_DEVICE_TYPE":
            defects.append(issue)
        else:
            incomplete.append(issue.model_copy(update={"code": "INSPECTION_INCOMPLETE", "category": "incomplete",
                "evidence": "uncertain", "diagnostics": {**issue.diagnostics, "diagnostic_code": issue.code}}))
    status = (ComparisonStatus.ERROR if result.errors else ComparisonStatus.FAIL if defects else
              ComparisonStatus.INCOMPLETE if incomplete else ComparisonStatus.PASS)
    data = {name: getattr(result, name) for name in type(result).model_fields}
    data.pop("review_issues", None)
    data.update(schema_version="panelsight.comparison.v2", algorithm_version="panelsight.comparison.algorithm.2.0.0",
                status=status, defects=defects, incomplete_issues=incomplete,
                localization=[i for i in result.localization if i.issue_id in {d.issue_id for d in defects}])
    if status == ComparisonStatus.INCOMPLETE:
        data["status_reason"] = "INCOMPLETE: required evidence could not be matched. Recapture or reprocess the crop."
    elif status == ComparisonStatus.PASS:
        data["status_reason"] = "MATCH: all required observations matched."
    elif status == ComparisonStatus.FAIL:
        data["status_reason"] = f"DEFECT: {len(defects)} confirmed defect(s)."
    data["summary"] = compute_summary(ComparisonResultV2.model_construct(**data))
    return ComparisonResultV2.model_validate(data)
