"""ABB PanelSight Phase 4 - Deterministic Industrial Comparison Engine.

AI for perception. Mathematics and programming for verification. Humans for ambiguity resolution.
"""
from .config import CONFIG_VERSION, ComparisonConfig, load_config
from .engine import ComparisonEngine, ComparisonOptions, compare
from .exceptions import ComparisonError, EvidenceError
from .schemas import ALGORITHM_VERSION, COMPARISON_SCHEMA_VERSION, ComparisonResult, ComparisonStatus

__version__ = "1.0.0"

__all__ = [
    "ALGORITHM_VERSION", "COMPARISON_SCHEMA_VERSION", "CONFIG_VERSION", "ComparisonConfig", "ComparisonEngine",
    "ComparisonError", "ComparisonOptions", "ComparisonResult", "ComparisonStatus", "EvidenceError", "compare",
    "load_config", "__version__",
]
