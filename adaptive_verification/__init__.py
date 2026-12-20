"""PanelSight Phase 3 adaptive visual verification."""

from .engine import AdaptiveInspectionEngine, AdaptiveInspectionResult, verify_existing
from .evaluation import VerificationTruth, diagnostics, evaluate
from .inference import execute_plan
from .io import load_evidence, load_plan, save_evidence
from .planner import build_plan
from .reconcile import reconcile
from .schemas import AdaptiveConfig, Finding, Plan, VerificationEvidence

__all__ = [
    "AdaptiveConfig", "AdaptiveInspectionEngine", "AdaptiveInspectionResult", "Finding", "Plan",
    "VerificationEvidence", "VerificationTruth", "build_plan", "diagnostics", "evaluate",
    "execute_plan", "load_evidence", "load_plan", "reconcile", "save_evidence", "verify_existing",
]
