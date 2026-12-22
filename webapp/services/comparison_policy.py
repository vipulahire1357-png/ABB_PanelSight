"""Identify stored comparisons that need the current decision policy."""
from comparison_engine.schemas import ALGORITHM_VERSION as LEGACY_ALGORITHM, COMPARISON_SCHEMA_VERSION
from comparison_engine.schemas_v2 import ALGORITHM_VERSION_V2 as SINGLE_ALGORITHM, COMPARISON_SCHEMA_VERSION_V2
from hierarchical_comparison import SCHEMA_VERSION as HIERARCHICAL_SCHEMA_VERSION
from hierarchical_comparison.schemas import ALGORITHM_VERSION as HIERARCHICAL_ALGORITHM
from hierarchical_comparison.schemas_v2 import ALGORITHM_VERSION_V2, SCHEMA_VERSION_V2
from hierarchical_comparison.schemas_v3 import ALGORITHM_VERSION_V3, SCHEMA_VERSION_V3
from hierarchical_comparison.schemas_v4 import ALGORITHM_VERSION_V4, SCHEMA_VERSION_V4
from comparison_engine.schemas_v3 import ALGORITHM_VERSION_V3 as SINGLE_V3_ALGORITHM, COMPARISON_SCHEMA_VERSION_V3

RECOMPARISON = "RECOMPARISON_REQUIRED"
POLICY_ALGORITHMS = {SCHEMA_VERSION_V4: ALGORITHM_VERSION_V4, COMPARISON_SCHEMA_VERSION_V3: SINGLE_V3_ALGORITHM}


def current_policy(header):
    expected = POLICY_ALGORITHMS.get(header.get("schema")) if header else None
    return bool(expected and expected == header.get("algorithm"))


def record_policy_current(record):
    return bool(record and current_policy({"schema": record.schema_version, "algorithm": record.algorithm_version}))
