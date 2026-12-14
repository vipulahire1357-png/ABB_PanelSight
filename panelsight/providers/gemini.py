"""Native Google Gemini provider using the official `google-genai` SDK.

- Structured output: response_mime_type=application/json + response_json_schema (local validation still applied).
- Thinking: model-specific. GEMINI_THINKING_LEVEL (e.g. LOW/MINIMAL where the model supports it) or
  GEMINI_THINKING_BUDGET; when neither is set the model default is used. Some models reject
  thinking_budget or MINIMAL (HTTP 400) - this is reported as a permanent configuration error.
- Context caching: implicit caching is automatic on supported models (stable A+B prefix first);
  explicit caching (caches.create) only when GEMINI_EXPLICIT_CACHE=true AND the prefix meets
  GEMINI_CACHE_MIN_TOKENS (checked with count_tokens). Never padded. Falls back to uncached.
- Images leave the ABB network: requires ALLOW_EXTERNAL_IMAGE_PROCESSING=true (validated in config).
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from .base import (AuthenticationError, PermanentProviderError, ProviderResponse, ProviderTimeout, RateLimitError,
                   TransientProviderError, Usage, VisionProvider, VisionRequest)
from .capabilities import ProviderCapabilities

log = logging.getLogger("panelsight.provider.gemini")


class NativeGeminiVisionProvider(VisionProvider):
    name = "gemini"

    def __init__(self, settings, client: Any = None, types_module: Any = None):
        self.s = settings
        if client is None or types_module is None:
            try:
                from google import genai
                from google.genai import types
            except ImportError as exc:  # pragma: no cover - depends on environment
                raise PermanentProviderError("google-genai is not installed. Run: pip install google-genai") from exc
            client = client or genai.Client(api_key=settings.gemini_api_key.get_secret_value())
            types_module = types_module or types
        self._client = client
        self._types = types_module

    @property
    def model(self) -> str:
        return self.s.gemini_model

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(server_side_schema=True, json_mode=True,
                                    explicit_cache=self.s.gemini_explicit_cache, implicit_cache_reporting=True,
                                    thinking_control=bool(self.s.gemini_thinking_level or
                                                          self.s.gemini_thinking_budget is not None),
                                    external_processing=True)

    def _thinking(self):
        t = self._types
        if self.s.gemini_thinking_level:
            return t.ThinkingConfig(thinking_level=self.s.gemini_thinking_level)
        if self.s.gemini_thinking_budget is not None:
            return t.ThinkingConfig(thinking_budget=self.s.gemini_thinking_budget)
        return None

    def build_config(self, req: VisionRequest, cache_handle: Optional[str]):
        kw: dict[str, Any] = {"temperature": 0.0, "max_output_tokens": self.s.gemini_max_output_tokens,
                              "response_mime_type": "application/json"}
        if req.structured and req.response_schema:
            kw["response_json_schema"] = req.response_schema
        if cache_handle:
            kw["cached_content"] = cache_handle          # system text lives in the cache
        else:
            kw["system_instruction"] = req.prompt.system_text
        th = self._thinking()
        if th is not None:
            kw["thinking_config"] = th
        return self._types.GenerateContentConfig(**kw)

    @staticmethod
    def map_error(exc: BaseException) -> Exception:
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        try:
            code = int(code) if code is not None else None
        except (TypeError, ValueError):
            code = None
        msg = f"{type(exc).__name__}: {str(exc)[:400]}"
        if code == 429:
            return RateLimitError(msg)
        if code in (401, 403):
            return AuthenticationError(msg)
        if code in (408, 500, 502, 503, 504):
            return TransientProviderError(msg)
        if code is not None and 400 <= code < 500:
            return PermanentProviderError(msg)
        name = type(exc).__name__.lower()
        if "timeout" in name:
            return ProviderTimeout(msg)
        if any(t in name for t in ("connect", "transport", "network", "servererror")):
            return TransientProviderError(msg)
        return PermanentProviderError(msg)

    async def generate(self, request: VisionRequest, cache_handle: Any = None) -> ProviderResponse:
        t = self._types
        contents = [t.Part.from_text(text=request.prompt.dynamic_text),
                    t.Part.from_bytes(data=request.image_bytes, mime_type=request.mime_type)]
        try:
            resp = await self._client.aio.models.generate_content(
                model=self.model, contents=contents, config=self.build_config(request, cache_handle))
        except Exception as exc:
            raise self.map_error(exc) from None
        um = getattr(resp, "usage_metadata", None)
        usage = Usage(
            input_tokens=getattr(um, "prompt_token_count", None),
            output_tokens=getattr(um, "candidates_token_count", None),
            cached_tokens=getattr(um, "cached_content_token_count", None),
            thinking_tokens=getattr(um, "thoughts_token_count", None),
            total_tokens=getattr(um, "total_token_count", None),
        ) if um is not None else Usage()
        try:
            text = resp.text
        except Exception:
            text = None
        return ProviderResponse(text=text, usage=usage, model=self.model)

    async def prepare_cache(self, prompt, scope: str, reference_hash: str, manager) -> Any:
        if not self.s.gemini_explicit_cache:
            manager.stats.skipped_reasons.append("gemini:explicit_cache_disabled(implicit caching only)")
            return None
        from ..caching.prompt_cache import cache_key
        from ..utils.fsutil import sha256_text
        key = cache_key(self.name, self.model, prompt.prompt_version, prompt.rules_hash, reference_hash,
                        sha256_text(prompt.reference_context))
        t = self._types

        async def create():
            counted = await self._client.aio.models.count_tokens(model=self.model, contents=prompt.system_text)
            n = getattr(counted, "total_tokens", None) or 0
            if n < self.s.gemini_cache_min_tokens:
                manager.stats.skipped_reasons.append(
                    f"gemini:prefix_below_minimum({n}<{self.s.gemini_cache_min_tokens}) - not padded")
                return None
            cache = await self._client.aio.caches.create(model=self.model, config=t.CreateCachedContentConfig(
                system_instruction=prompt.system_text, ttl=f"{self.s.gemini_cache_ttl_s}s",
                display_name=f"panelsight-{scope}"[:120]))
            return cache.name

        async def delete(handle):
            await self._client.aio.caches.delete(name=handle)

        return await manager.get_or_create(key, f"{self.name}:{scope}", create, delete)

    async def aclose(self) -> None:
        aio = getattr(self._client, "aio", None)
        closer = getattr(aio, "aclose", None)
        if closer:
            try:
                await closer()
            except Exception:  # pragma: no cover
                pass
