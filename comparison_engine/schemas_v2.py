"""Current single-device result contract with historical v1 read support."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, WithJsonSchema, model_validator

from .schemas import ComparisonResult, ComparisonStatus, IssueRecord, _Strict

COMPARISON_SCHEMA_VERSION_V2 = "panelsight.comparison.v2"
ALGORITHM_VERSION_V2 = "panelsight.comparison.algorithm.2.0.0"


class SummaryV2(_Strict):
    expected_ferrules: int = 0
    observed_ferrules: int = 0
    matched_ferrules: int = 0
    wrong_ferrules: int = 0
    misplaced_ferrules: int = 0
    swap_groups: int = 0
    missing_ferrules: int = 0
    extra_ferrules: int = 0
    defects: int = 0
    errors: int = 0
    incomplete_positions: int = 0
    incomplete_observations: int = 0
    incomplete_findings: int = 0


class ComparisonResultV2(ComparisonResult):
    schema_version: Literal["panelsight.comparison.v2"] = COMPARISON_SCHEMA_VERSION_V2  # type: ignore[assignment]
    algorithm_version: str = ALGORITHM_VERSION_V2
    status: Annotated[ComparisonStatus, WithJsonSchema({"type": "string", "enum": ["PASS", "FAIL", "INCOMPLETE", "ERROR"]})]
    review_issues: list[IssueRecord] = Field(default_factory=list, exclude=True)
    incomplete_issues: list[IssueRecord] = Field(default_factory=list)
    summary: SummaryV2 = Field(default_factory=SummaryV2)

    @model_validator(mode="after")
    def _classifications(self):
        if self.status == ComparisonStatus.REVIEW or self.review_issues:
            raise ValueError("Review is not a current comparison classification")
        if any(i.category != "incomplete" for i in self.incomplete_issues):
            raise ValueError("Incomplete evidence must use the incomplete category")
        if any(i.code == "WRONG_DEVICE_TYPE" for i in self.defects):
            raise ValueError("Device type alone cannot establish a defect")
        if any(i.color_role == "review" for i in self.localization):
            raise ValueError("Incomplete evidence cannot be annotated as a defect")
        return self
