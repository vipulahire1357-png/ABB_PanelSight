"""ABB PanelSight - Phase 1 Common Inspection Engine.

AI for perception. Programming for deterministic processing. Humans for ambiguity resolution.
"""
from .config import Settings, load_settings
from .engine import InspectionEngine, InspectionOptions, InspectionResult
from .schemas import SCHEMA_VERSION, PerceptionResult, ProcessingStatus

__version__ = "1.0.0"

__all__ = [
    "InspectionEngine",
    "InspectionOptions",
    "InspectionResult",
    "PerceptionResult",
    "ProcessingStatus",
    "SCHEMA_VERSION",
    "Settings",
    "load_settings",
    "__version__",
]
