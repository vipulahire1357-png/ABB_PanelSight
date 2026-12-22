"""ABB PanelSight hierarchical deterministic comparison engine (Phase 4 + Phase 5).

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

from .schemas_v2 import ALGORITHM_VERSION_V2, SCHEMA_VERSION_V2, HierarchicalComparisonResultV2
from .schemas_v3 import ALGORITHM_VERSION_V3, SCHEMA_VERSION_V3, HierarchicalComparisonResultV3
from .schemas_v4 import ALGORITHM_VERSION_V4, SCHEMA_VERSION_V4, HierarchicalComparisonResultV4
from .signature import SIGNATURE_SCHEMA, SignatureError, WiringSignature, build_wiring_signature, load_signature
from .wiring_config import WIRING_CONFIG_VERSION, WiringConfig, load_wiring_config

__version__ = "0.5.0"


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
    "ALGORITHM_VERSION_V2", "SCHEMA_VERSION_V2", "HierarchicalComparisonResultV2", "SIGNATURE_SCHEMA", "SignatureError",
    "ALGORITHM_VERSION_V3", "SCHEMA_VERSION_V3", "HierarchicalComparisonResultV3",
    "ALGORITHM_VERSION_V4", "SCHEMA_VERSION_V4", "HierarchicalComparisonResultV4",
    "WiringSignature", "build_wiring_signature", "load_signature", "WIRING_CONFIG_VERSION", "WiringConfig",
    "load_wiring_config",
]
