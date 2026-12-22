"""Current contract retaining each confirmed defect category. Older reports stay unchanged."""
from typing import Annotated, Literal

from pydantic import Field, WithJsonSchema, model_validator

from inspection_engine.quality_policy import DEFECT_CODES
from .schemas import Verdict
from .schemas_v2 import HierarchicalComparisonResultV2
from .schemas_v3 import SummaryV3, WiringSummaryV3

SCHEMA_VERSION_V4 = "panelsight.hierarchical_comparison.v4"
ALGORITHM_VERSION_V4 = "panelsight.hierarchical_comparison.algorithm.4.0.0"


class HierarchicalComparisonResultV4(HierarchicalComparisonResultV2):
    schema_version: Literal["panelsight.hierarchical_comparison.v4"] = SCHEMA_VERSION_V4  # type: ignore[assignment]
    algorithm_version: str = ALGORITHM_VERSION_V4
    status: Annotated[Verdict, WithJsonSchema({"type": "string", "enum": ["PASS", "FAIL", "INCOMPLETE", "ERROR"]})]
    summary: SummaryV3 = Field(default_factory=SummaryV3)
    wiring_summary: WiringSummaryV3 = Field(default_factory=WiringSummaryV3)

    @model_validator(mode="after")
    def _current_classifications(self):
        if any(f.category == "review" or (f.category == "defect" and f.code not in DEFECT_CODES)
               for f in self.findings):
            raise ValueError("Only canonical confirmed defects may be published")
        verdicts = [self.status, *(d.verdict for d in self.devices), *(d.label.verdict for d in self.devices)]
        verdicts.extend(r.verdict for d in self.wiring for r in (d.upper, d.lower))
        verdicts.extend(f.verdict for d in self.wiring for r in (d.upper, d.lower) for f in r.ferrules)
        if Verdict.REVIEW in verdicts or any(r.status == "REVIEW" for d in self.wiring for r in (d.upper, d.lower)):
            raise ValueError("Review is not a quality verdict")
        return self
