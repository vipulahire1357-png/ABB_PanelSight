"""Provider abstraction, request/response types and error taxonomy."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from typing import Any, Optional

from ..prompts.templates import PromptBundle
from .capabilities import ProviderCapabilities


class ProviderError(Exception):
    transient = False
    issue = "PROVIDER_ERROR"


class TransientProviderError(ProviderError):
    transient = True


class ProviderTimeout(TransientProviderError):
    issue = "REQUEST_TIMEOUT"


class RateLimitError(TransientProviderError):
    issue = "RATE_LIMITED"

    def __init__(self, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


class PermanentProviderError(ProviderError):
    transient = False


class AuthenticationError(PermanentProviderError):
    pass


@dataclass
class Usage:
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cached_tokens: Optional[int] = None
    thinking_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


@dataclass
class VisionRequest:
    request_id: str
    correlation_id: str
    crop_id: str
    image_id: str
    image_source_path: str
    roi_type: str
    kind: str                          # "observe" | "propose"
    image_bytes: bytes
    mime_type: str
    prompt: PromptBundle
    expected_marks: list[int]
    mark_boxes_orig: dict[int, list[int]] = field(default_factory=dict)
    crop_bbox_orig: list[int] = field(default_factory=list)
    scale: float = 1.0
    sent_size: tuple[int, int] = (0, 0)
    structured: bool = True
    response_schema: Optional[dict] = None
    cache_scope: str = ""
    reference_hash: str = ""
    candidate_kinds: dict[int, str] = field(default_factory=dict)


@dataclass
class ProviderResponse:
    text: Optional[str]
    usage: Usage
    model: str
    simulated: bool = False
    http_status: Optional[int] = None
    notes: list[str] = field(default_factory=list)


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(value)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


class VisionProvider(abc.ABC):
    name: str = "base"
    simulated: bool = False

    @property
    @abc.abstractmethod
    def model(self) -> str: ...

    @property
    @abc.abstractmethod
    def capabilities(self) -> ProviderCapabilities: ...

    @abc.abstractmethod
    async def generate(self, request: VisionRequest, cache_handle: Any = None) -> ProviderResponse: ...

    async def prepare_cache(self, prompt: PromptBundle, scope: str, reference_hash: str, manager) -> Any:
        """Return a provider cache handle or None (uncached). Default: no explicit caching."""
        manager.stats.skipped_reasons.append(f"{self.name}:explicit_cache_unsupported")
        return None

    async def aclose(self) -> None:
        return None
