"""Declared provider capabilities. Only capabilities verified (or explicitly configured) are enabled."""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ProviderCapabilities:
    server_side_schema: bool        # strict JSON-schema enforcement by the server
    json_mode: bool                 # JSON-object output mode
    explicit_cache: bool            # explicit context cache objects
    implicit_cache_reporting: bool  # cached-token counts may be reported in usage
    thinking_control: bool          # model-specific thinking configuration
    external_processing: bool       # images leave the ABB network
    simulated: bool = False

    def as_dict(self) -> dict:
        return asdict(self)
