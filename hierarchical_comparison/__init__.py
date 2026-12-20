"""ABB PanelSight Phase 4 - hierarchical deterministic comparison engine.

AI provides visual observations. Geometry establishes physical relationships. Golden
References establish expected configurations. Deterministic rules establish verdicts.
Offline: no ABBY or Gemini requests are made by this package.
"""
from .attestations import ATTESTATION_SCHEMA, AbsenceAttestation, create_absence_attestation
from .config import CONFIG_VERSION, HierarchicalComparisonConfig, load_config
from .engine import HierarchicalComparisonEngine, compare_hierarchical
from .evidence import ComparisonInputs, validate_evidence
from .routing import is_hierarchical_evidence
from .exceptions import ConfigurationError, EvidenceError, HierarchicalComparisonError
from .schemas import (
    ALGORITHM_VERSION, CATEGORY_OF, DEFECT_CODES, ERROR_CODES, REVIEW_CODES, SCHEMA_VERSION, Finding,
    HierarchicalComparisonResult, Verdict,
)

__version__ = "0.4.0"


def render_comparison(*args, **kwargs):
    """Lazy import keeps OpenCV optional for non-visual callers."""
    from .visualization import render_comparison as _render
    return _render(*args, **kwargs)


__all__ = [
    "ALGORITHM_VERSION", "ATTESTATION_SCHEMA", "AbsenceAttestation", "CATEGORY_OF", "CONFIG_VERSION", "ComparisonInputs",
    "ConfigurationError", "DEFECT_CODES", "ERROR_CODES", "EvidenceError", "Finding", "HierarchicalComparisonConfig",
    "HierarchicalComparisonEngine", "HierarchicalComparisonError", "HierarchicalComparisonResult", "REVIEW_CODES",
    "SCHEMA_VERSION", "Verdict", "compare_hierarchical", "create_absence_attestation", "load_config",
    "is_hierarchical_evidence", "render_comparison", "validate_evidence", "__version__",
]
