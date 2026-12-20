"""Bounded, collision-safe persistence for Phase 3 evidence."""
from __future__ import annotations

from spatial_engine.io import read_json, write_json_new

from .schemas import Plan, VerificationEvidence


def load_plan(source) -> Plan:
    data = source if isinstance(source, dict) else read_json(source)
    plan = Plan.model_validate(data)
    plan.require_integrity()
    return plan


def load_evidence(source) -> VerificationEvidence:
    data = source if isinstance(source, dict) else read_json(source)
    evidence = VerificationEvidence.model_validate(data)
    evidence.require_integrity()
    return evidence


def save_evidence(evidence: VerificationEvidence, path):
    evidence.require_integrity()
    return write_json_new(path, evidence.model_dump(mode="json"))
