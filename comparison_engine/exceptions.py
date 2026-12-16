"""Comparison exceptions. Evidence failures carry a stable processing error code."""
from __future__ import annotations


class ComparisonError(Exception):
    """Base class for comparison engine errors."""


class EvidenceError(ComparisonError):
    """Evidence is missing, corrupt or inconsistent; the comparison must return ERROR."""

    def __init__(self, code: str, message: str, **details) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class ConfigurationError(ComparisonError):
    """Invalid comparison configuration or options."""
