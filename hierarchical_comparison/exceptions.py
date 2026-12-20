"""Phase 4 exceptions. Evidence failures carry a stable processing error code."""
from __future__ import annotations


class HierarchicalComparisonError(Exception):
    """Base class for hierarchical comparison errors."""


class EvidenceError(HierarchicalComparisonError):
    """Evidence is missing, corrupt, tampered or inconsistent; the comparison returns ERROR."""

    def __init__(self, code: str, message: str, **details) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class ConfigurationError(HierarchicalComparisonError):
    """Invalid Phase 4 configuration."""
