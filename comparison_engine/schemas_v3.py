"""Current single-device comparison contract."""
from typing import Annotated, Literal

from pydantic import Field, WithJsonSchema, model_validator

from inspection_engine.quality_policy import DEFECT_CODES
from .schemas import ComparisonResult, ComparisonStatus, IssueRecord
from .schemas_v2 import SummaryV2

COMPARISON_SCHEMA_VERSION_V3 = "panelsight.comparison.v3"
ALGORITHM_VERSION_V3 = "panelsight.comparison.algorithm.3.0.0"


class ComparisonResultV3(ComparisonResult):
    schema_version: Literal["panelsight.comparison.v3"] = COMPARISON_SCHEMA_VERSION_V3  # type: ignore[assignment]
    algorithm_version: str = ALGORITHM_VERSION_V3
    status: Annotated[ComparisonStatus, WithJsonSchema({"type": "string", "enum": ["PASS", "FAIL", "INCOMPLETE", "ERROR"]})]
    review_issues: list[IssueRecord] = Field(default_factory=list, exclude=True)
    incomplete_issues: list[IssueRecord] = Field(default_factory=list)
    summary: SummaryV2 = Field(default_factory=SummaryV2)

    @model_validator(mode="after")
    def _current_classifications(self):
        if self.status == ComparisonStatus.REVIEW or self.review_issues:
            raise ValueError("Review is not a quality verdict")
        if any(i.category != "incomplete" for i in self.incomplete_issues):
            raise ValueError("Incomplete evidence must use the incomplete category")
        if any(i.code not in DEFECT_CODES or i.evidence != "confirmed" for i in self.defects):
            raise ValueError("Only canonical confirmed defects may be published")
        if any(i.color_role == "review" for i in self.localization):
            raise ValueError("Incomplete evidence cannot be annotated as a defect")
        return self
