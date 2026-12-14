import asyncio
import base64
import json

import httpx
import pytest

from panelsight.config import ConfigError
from panelsight.prompts.templates import build_observe_prompt
from panelsight.providers import create_provider
from panelsight.providers.abby import AbbyVisionProvider, extract_text, extract_usage
from panelsight.providers.base import (AuthenticationError, PermanentProviderError, RateLimitError,
                                       TransientProviderError, VisionRequest, parse_retry_after)
from panelsight.providers.gemini import NativeGeminiVisionProvider
from panelsight.providers.mock import MockVisionProvider
from panelsight.verification.schema import observation_json_schema
from tests.conftest import make_settings
from tests.fixtures.fake_genai import APIError, FakeClient, types


def req(marks=(1, 2), structured=True):
    return VisionRequest(request_id="r", correlation_id="corr-123", crop_id="crop_001", image_id="image_001",
                         image_source_path="x", roi_type="upper_terminal_row", kind="observe", image_bytes=b"\x89PNGdata",
                         mime_type="image/png", prompt=build_observe_prompt("REFCTX", "upper_terminal_row", list(marks)),
                         expected_marks=list(marks), structured=structured,
                         response_schema=observation_json_schema(list(marks)) if structured else None)


def abby(tmp_path, handler, **over):
    s = make_settings(tmp_path, vision_provider="abby", abby_api_key="secret-key-123456", abby_model="verified-model",
                      **over)
    return AbbyVisionProvider(s, transport=httpx.MockTransport(handler))


def chat(text, usage=None):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": usage or {}})


def test_abby_payload_preserves_abby_file_format(tmp_path):
    seen = {}

    def h(request):
        seen["body"] = json.loads(request.content)
        seen["headers"] = request.headers
        return chat('{"observations": []}', {"prompt_tokens": 10, "completion_tokens": 2,
                                              "prompt_tokens_details": {"cached_tokens": 6}})
    p = abby(tmp_path, h)
    r = asyncio.run(p.generate(req()))
    body = seen["body"]
    part = body["messages"][1]["content"][1]
    assert part == {"type": "file", "url": base64.b64encode(b"\x89PNGdata").decode(), "mime_type": "image/png",
                    "media_type": "image/png", "filename": "image.png"}
    assert body["messages"][0]["role"] == "system" and "REFCTX" in body["messages"][0]["content"]
    assert body["response_format"] == {"type": "json_object"}
    for forbidden in ("thinking_config", "cached_content", "response_json_schema", "generationConfig"):
        assert forbidden not in json.dumps(body)
    assert seen["headers"]["authorization"] == "Bearer secret-key-123456"
    assert seen["headers"]["x-correlation-id"] == "corr-123"
    assert r.usage.cached_tokens == 6 and r.usage.input_tokens == 10


def test_abby_json_schema_mode_only_when_configured(tmp_path):
    seen = {}

    def h(request):
        seen["body"] = json.loads(request.content)
        return chat("{}")
    asyncio.run(abby(tmp_path, h, abby_response_mode="json_schema").generate(req()))
    rf = seen["body"]["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    asyncio.run(abby(tmp_path, h, abby_response_mode="none").generate(req()))
    assert "response_format" not in seen["body"]


@pytest.mark.parametrize("status,exc", [(401, AuthenticationError), (403, AuthenticationError),
                                        (429, RateLimitError), (503, TransientProviderError),
                                        (400, PermanentProviderError), (404, PermanentProviderError)])
def test_abby_error_classification(tmp_path, status, exc):
    def h(request):
        return httpx.Response(status, json={"error": {"message": "nope"}}, headers={"Retry-After": "7"})
    with pytest.raises(exc) as ei:
        asyncio.run(abby(tmp_path, h).generate(req()))
    if status == 429:
        assert ei.value.retry_after == 7.0
    assert "secret-key" not in str(ei.value)


def test_abby_response_format_rejection_falls_back_without_weakening_validation(tmp_path):
    calls = []

    def h(request):
        body = json.loads(request.content)
        calls.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "response_format not supported"}})
        return chat("{}")
    p = abby(tmp_path, h)
    r = asyncio.run(p.generate(req()))
    assert len(calls) == 2 and r.notes and p.capabilities.json_mode is False


def test_abby_transport_errors_are_transient(tmp_path):
    def h(request):
        raise httpx.ConnectError("down")
    with pytest.raises(TransientProviderError):
        asyncio.run(abby(tmp_path, h).generate(req()))


def test_extract_helpers():
    assert extract_text({"choices": [{"message": {"content": [{"type": "text", "text": "a"}, {"text": "b"}]}}]}) == "ab"
    assert extract_text({"output_text": "x"}) == "x"
    assert extract_text({}) is None
    u = extract_usage({"usage": {"input_tokens": 3, "output_tokens": 4, "completion_tokens_details": {"reasoning_tokens": 2}}})
    assert (u.input_tokens, u.output_tokens, u.thinking_tokens) == (3, 4, 2)
    assert parse_retry_after("2.5") == 2.5 and parse_retry_after("junk") is None


def gem(tmp_path, client, **over):
    s = make_settings(tmp_path, vision_provider="gemini", gemini_api_key="k" * 20, gemini_model="test-model",
                      allow_external_image_processing=True, **over)
    return NativeGeminiVisionProvider(s, client=client, types_module=types)


def test_gemini_structured_config_and_usage(tmp_path):
    c = FakeClient(text='{"observations": []}')
    p = gem(tmp_path, c, gemini_thinking_level="LOW")
    r = asyncio.run(p.generate(req()))
    cfg = c.calls[0]["config"].kw
    assert cfg["response_mime_type"] == "application/json"
    assert cfg["response_json_schema"]["properties"]["observations"]["items"]["properties"]["mark"]["enum"] == [1, 2]
    assert cfg["thinking_config"].kw == {"thinking_level": "LOW"}
    assert cfg["temperature"] == 0.0 and "REFCTX" in cfg["system_instruction"]
    assert c.calls[0]["model"] == "test-model"
    assert r.usage.input_tokens == 100 and r.usage.thinking_tokens == 3 and r.usage.output_tokens == 20


def test_gemini_thinking_omitted_by_default_and_budget(tmp_path):
    c = FakeClient()
    asyncio.run(gem(tmp_path, c).generate(req()))
    assert "thinking_config" not in c.calls[0]["config"].kw
    c2 = FakeClient()
    asyncio.run(gem(tmp_path, c2, gemini_thinking_budget=0).generate(req()))
    assert c2.calls[0]["config"].kw["thinking_config"].kw == {"thinking_budget": 0}


def test_gemini_cached_content_replaces_system_instruction(tmp_path):
    c = FakeClient()
    r = asyncio.run(gem(tmp_path, c).generate(req(), cache_handle="cachedContents/9"))
    kw = c.calls[0]["config"].kw
    assert kw["cached_content"] == "cachedContents/9" and "system_instruction" not in kw
    assert r.usage.cached_tokens == 90


@pytest.mark.parametrize("code,exc", [(429, RateLimitError), (401, AuthenticationError), (503, TransientProviderError),
                                      (400, PermanentProviderError)])
def test_gemini_error_mapping(tmp_path, code, exc):
    with pytest.raises(exc):
        asyncio.run(gem(tmp_path, FakeClient(error=APIError(code))).generate(req()))


def test_no_silent_fallback_between_providers(tmp_path):
    with pytest.raises(ConfigError):
        create_provider(make_settings(tmp_path, vision_provider="abby"))
    with pytest.raises(ConfigError):
        create_provider(make_settings(tmp_path, vision_provider="gemini", gemini_api_key="k" * 20, gemini_model="m"))
    assert isinstance(create_provider(make_settings(tmp_path)), MockVisionProvider)


def test_mock_without_truth_sidecar_reports_unreadable(tmp_path):
    p = MockVisionProvider(make_settings(tmp_path))
    r = req()
    r.image_source_path = str(tmp_path / "real_photo.jpg")
    r.mark_boxes_orig = {1: [0, 0, 10, 10], 2: [20, 0, 30, 10]}
    out = json.loads(asyncio.run(p.generate(r)).text)
    assert all(o["status"] == "UNREADABLE" for o in out["observations"])
    assert p.simulated and p.capabilities.simulated
