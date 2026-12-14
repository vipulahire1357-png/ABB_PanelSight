"""ABB Abby gateway provider (OpenAI-style chat completions).

Payload format `abby_file` reconstructs the image format described for the original prototype
({"type": "file", "url": <raw base64>, "mime_type", "media_type", "filename"}). The original repository
could not be retrieved during this build, so this format is UNVERIFIED and must be confirmed against
the Abby developer documentation; `openai_url` is available as an alternative.
No native Gemini parameters are sent. JSON-schema response mode, reasoning effort and caching are
only used when explicitly configured, because they are not verified for the gateway.
"""
from __future__ import annotations

import base64
import logging
from typing import Any, Optional

import httpx

from .base import (AuthenticationError, PermanentProviderError, ProviderResponse, RateLimitError,
                   TransientProviderError, Usage, VisionProvider, VisionRequest, parse_retry_after, ProviderTimeout)
from .capabilities import ProviderCapabilities

log = logging.getLogger("panelsight.provider.abby")
RETRYABLE_STATUS = {408, 409, 425, 500, 502, 503, 504}


def extract_text(data: Any) -> Optional[str]:
    if isinstance(data, dict):
        choices = data.get("choices")
        if choices and isinstance(choices, list) and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                return "".join(p.get("text", "") for p in content if isinstance(p, dict))
            if content:
                return content
            if choices[0].get("text"):
                return choices[0]["text"]
        for key in ("output_text", "answer", "response", "content", "text", "message"):
            v = data.get(key)
            if isinstance(v, str) and v.strip():
                return v
            if isinstance(v, dict):
                nested = extract_text(v)
                if nested:
                    return nested
    return None


def extract_usage(data: Any) -> Usage:
    usage = (data or {}).get("usage") or {} if isinstance(data, dict) else {}
    details = usage.get("completion_tokens_details") or {}
    pdetails = usage.get("prompt_tokens_details") or {}
    return Usage(
        input_tokens=usage.get("prompt_tokens", usage.get("input_tokens")),
        output_tokens=usage.get("completion_tokens", usage.get("output_tokens")),
        cached_tokens=pdetails.get("cached_tokens"),
        thinking_tokens=details.get("reasoning_tokens"),
        total_tokens=usage.get("total_tokens"),
    )


def error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except Exception:
        return response.text[:500]
    err = data.get("error") or data.get("detail") or data if isinstance(data, dict) else data
    if isinstance(err, dict):
        return " ".join(f"{err.get('message', '')} {err.get('details', '')}".split())[:500]
    return " ".join(str(err).split())[:500]


class AbbyVisionProvider(VisionProvider):
    name = "abby"

    def __init__(self, settings, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.s = settings
        key = settings.abby_api_key.get_secret_value()
        auth_value = f"{settings.abby_auth_scheme} {key}".strip() if settings.abby_auth_scheme else key
        verify: Any = settings.ca_bundle if settings.ca_bundle else settings.verify_tls
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.request_timeout_s, connect=min(15.0, settings.request_timeout_s)),
            verify=verify, transport=transport, follow_redirects=False,
            headers={settings.abby_auth_header: auth_value, "Content-Type": "application/json",
                     "Accept": "application/json"},
        )
        self._json_mode = settings.abby_response_mode
        self.notes: list[str] = []

    @property
    def model(self) -> str:
        return self.s.abby_model

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(server_side_schema=self._json_mode == "json_schema",
                                    json_mode=self._json_mode != "none", explicit_cache=False,
                                    implicit_cache_reporting=True, thinking_control=bool(self.s.abby_reasoning_effort),
                                    external_processing=False)

    def _image_part(self, req: VisionRequest) -> dict:
        b64 = base64.b64encode(req.image_bytes).decode("ascii")
        fname = "image.png" if req.mime_type == "image/png" else "image.jpg"
        if self.s.abby_image_format == "abby_file":
            return {"type": "file", "url": b64, "mime_type": req.mime_type, "media_type": req.mime_type,
                    "filename": fname}
        return {"type": "image_url", "image_url": {"url": f"data:{req.mime_type};base64,{b64}"}}

    def build_payload(self, req: VisionRequest) -> dict:
        p = req.prompt
        payload: dict[str, Any] = {
            "model": self.s.abby_model,
            "temperature": self.s.abby_temperature,
            "max_tokens": self.s.abby_max_output_tokens,
            "messages": [
                {"role": "system", "content": p.system_text},          # stable prefix (A + B)
                {"role": "user", "content": [{"type": "text", "text": p.dynamic_text}, self._image_part(req)]},
            ],
        }
        if self._json_mode == "json_schema" and req.structured and req.response_schema:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "panelsight_observations", "strict": True, "schema": req.response_schema}}
        elif self._json_mode in ("json_object", "json_schema"):
            payload["response_format"] = {"type": "json_object"}
        if self.s.abby_reasoning_effort:
            payload["reasoning_effort"] = self.s.abby_reasoning_effort
        return payload

    def _raise_for(self, r: httpx.Response) -> None:
        msg = f"HTTP {r.status_code}: {error_message(r)}"
        if r.status_code in (401, 403):
            raise AuthenticationError(msg)
        if r.status_code == 429:
            raise RateLimitError(msg, parse_retry_after(r.headers.get("Retry-After")))
        if r.status_code in RETRYABLE_STATUS:
            raise TransientProviderError(msg)
        raise PermanentProviderError(msg)

    async def _post(self, payload: dict, correlation_id: str) -> httpx.Response:
        headers = {"X-Correlation-ID": correlation_id} if self.s.abby_send_correlation_header else {}
        try:
            return await self._client.post(self.s.abby_endpoint, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"timeout: {type(exc).__name__}") from None
        except httpx.TransportError as exc:
            raise TransientProviderError(f"transport error: {type(exc).__name__}: {exc}") from None

    async def generate(self, request: VisionRequest, cache_handle: Any = None) -> ProviderResponse:
        payload = self.build_payload(request)
        r = await self._post(payload, request.correlation_id)
        notes: list[str] = []
        if r.status_code in (400, 422) and "response_format" in payload:
            msg = error_message(r).lower()
            if any(t in msg for t in ("response_format", "json_object", "json_schema", "json mode")):
                # Gateway rejects the output-mode parameter. Continue without it; local strict
                # validation is unchanged, so this never weakens acceptance criteria.
                self._json_mode = "none"
                note = "abby: response_format rejected by gateway; continuing with local strict validation only"
                log.warning(note)
                self.notes.append(note)
                notes.append(note)
                payload.pop("response_format", None)
                r = await self._post(payload, request.correlation_id)
        if r.status_code >= 400:
            self._raise_for(r)
        try:
            data = r.json()
        except ValueError:
            raise TransientProviderError("gateway returned non-JSON body") from None
        return ProviderResponse(text=extract_text(data), usage=extract_usage(data), model=self.model,
                                http_status=r.status_code, notes=notes)

    async def aclose(self) -> None:
        await self._client.aclose()
