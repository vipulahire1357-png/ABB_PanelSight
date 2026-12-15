import asyncio
import base64
import json

import httpx
import pytest

from inspection_engine.abby_client import AbbyClient, ImagePart, extract_usage, parse_retry_after
from inspection_engine.config import Settings
from inspection_engine.exceptions import (
    AbbyAuthError, AbbyEmptyResponseError, AbbyModelError, AbbyRateLimitError, AbbyServerError,
    AbbyTimeoutError, AbbyTruncatedError, ConfigError, DeadlineExceededError,
)

from .conftest import TEST_KEY


def ok_body(text='{"a":1}', finish="stop", usage=None):
    return {"model": "gemini-3.8-flash", "choices": [{"message": {"role": "assistant", "content": text},
            "finish_reason": finish}], "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5,
            "total_tokens": 15, "prompt_tokens_details": {"cached_tokens": 4}}}


class Recorder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


def run(settings, handler, sleeps=None, **kw):
    async def go():
        async def fake_sleep(d):
            if sleeps is not None:
                sleeps.append(d)
        async with AbbyClient(settings, transport=httpx.MockTransport(handler), sleep=fake_sleep) as c:
            return await c.complete(system="sys", text="hi", images=[ImagePart(b"\xff\xd8abc", "image/jpeg", "device.jpg")], **kw)
    return asyncio.run(go())


@pytest.fixture
def s():
    return Settings(api_key=TEST_KEY, max_retries=3)


def test_requires_api_key():
    with pytest.raises(ConfigError):
        AbbyClient(Settings())


def test_payload_contract_and_auth(s):
    rec = Recorder([httpx.Response(200, json=ok_body())])
    resp = run(s, rec)
    req = rec.requests[0]
    assert str(req.url) == "https://api.abby.abb.com/api/v1/chat/completions"
    assert req.headers["Authorization"] == f"Bearer {TEST_KEY}"
    body = json.loads(req.content)
    assert body["model"] == "gemini-3.8-flash" and body["temperature"] == 0
    assert body["max_tokens"] == 4096 and body["response_format"] == {"type": "json_object"}
    assert "reasoning_effort" not in body
    part = body["messages"][1]["content"][1]
    assert part == {"type": "file", "url": base64.b64encode(b"\xff\xd8abc").decode(), "mime_type": "image/jpeg",
                    "media_type": "image/jpeg", "filename": "device.jpg"}
    assert not part["url"].startswith("data:")
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert resp.text == '{"a":1}' and resp.usage.input_tokens == 10 and resp.usage.cached_tokens == 4
    assert resp.attempts == 1 and resp.retries == 0 and not resp.truncated


def test_custom_auth_header():
    s = Settings(api_key=TEST_KEY, auth_header="x-api-key", auth_scheme="")
    rec = Recorder([httpx.Response(200, json=ok_body())])
    run(s, rec)
    assert rec.requests[0].headers["x-api-key"] == TEST_KEY
    assert "authorization" not in rec.requests[0].headers


def test_auth_failure_not_retried_and_redacted(s):
    rec = Recorder([httpx.Response(401, json={"error": {"message": f"bad key {TEST_KEY}"}})])
    with pytest.raises(AbbyAuthError) as exc:
        run(s, rec)
    assert len(rec.requests) == 1 and TEST_KEY not in str(exc.value)


def test_invalid_model_not_retried(s):
    rec = Recorder([httpx.Response(400, json={"error": {"message": "Unknown model gemini-x"}})])
    with pytest.raises(AbbyModelError):
        run(s, rec)
    assert len(rec.requests) == 1


def test_rate_limit_respects_retry_after(s):
    sleeps = []
    rec = Recorder([httpx.Response(429, headers={"Retry-After": "7"}, json={"error": "slow down"}),
                    httpx.Response(200, json=ok_body())])
    resp = run(s, rec, sleeps)
    assert sleeps == [7.0] and resp.retries == 1 and resp.attempts == 2


def test_transient_server_errors_then_success(s):
    sleeps = []
    rec = Recorder([httpx.Response(503, text="unavailable"), httpx.Response(502, text="bad gw"),
                    httpx.Response(200, json=ok_body())])
    resp = run(s, rec, sleeps)
    assert resp.retries == 2 and len(sleeps) == 2
    assert 1.0 <= sleeps[0] <= 1.5 and 2.0 <= sleeps[1] <= 3.0  # exponential backoff + jitter


def test_retry_exhaustion(s):
    rec = Recorder([httpx.Response(500, text="boom")])
    with pytest.raises(AbbyServerError) as exc:
        run(s, rec, [])
    assert len(rec.requests) == 4 and exc.value.retries == 3 and exc.value.attempts == 4


def test_timeout_retried_then_raised():
    s = Settings(api_key=TEST_KEY, max_retries=1)
    rec = Recorder([httpx.ReadTimeout("timeout")])
    with pytest.raises(AbbyTimeoutError):
        run(s, rec, [])
    assert len(rec.requests) == 2


def test_network_error_retried(s):
    rec = Recorder([httpx.ConnectError("refused"), httpx.Response(200, json=ok_body())])
    assert run(s, rec, []).retries == 1


def test_json_mode_unsupported_fallback(s):
    rec = Recorder([httpx.Response(400, json={"error": {"message": "response_format json_object not supported"}}),
                    httpx.Response(200, json=ok_body())])
    resp = run(s, rec, [])
    first, second = (json.loads(r.content) for r in rec.requests)
    assert "response_format" in first and "response_format" not in second
    assert resp.json_mode_used is False and resp.retries == 0


def test_json_mode_rejected_without_fallback():
    s = Settings(api_key=TEST_KEY, json_mode_fallback=False)
    rec = Recorder([httpx.Response(400, json={"error": {"message": "response_format not supported"}})])
    from inspection_engine.exceptions import AbbyJsonModeUnsupportedError
    with pytest.raises(AbbyJsonModeUnsupportedError):
        run(s, rec, [])


def test_empty_response_retried_then_fails():
    s = Settings(api_key=TEST_KEY, max_retries=1)
    rec = Recorder([httpx.Response(200, json=ok_body(text=""))])
    with pytest.raises(AbbyEmptyResponseError):
        run(s, rec, [])
    assert len(rec.requests) == 2


def test_truncated_detection(s):
    rec = Recorder([httpx.Response(200, json=ok_body(text='{"device": {"name": "VM', finish="length"))])
    resp = run(s, rec)
    assert resp.truncated is True
    rec2 = Recorder([httpx.Response(200, json=ok_body(text="", finish="length"))])
    with pytest.raises(AbbyTruncatedError):
        run(s, rec2)


def test_deadline_exceeded(s):
    import time
    rec = Recorder([httpx.Response(503, text="x")])
    with pytest.raises(DeadlineExceededError):
        run(s, rec, [], deadline=time.monotonic() + 0.5)


def test_strict_schema_and_reasoning_only_when_enabled():
    s = Settings(api_key=TEST_KEY, strict_schema=True, reasoning_effort="low")
    rec = Recorder([httpx.Response(200, json=ok_body())])

    async def go():
        async with AbbyClient(s, transport=httpx.MockTransport(rec)) as c:
            await c.complete(system="s", text="t", json_schema={"type": "object"})
    asyncio.run(go())
    body = json.loads(rec.requests[0].content)
    assert body["response_format"]["type"] == "json_schema" and body["reasoning_effort"] == "low"


def test_concurrency_limit_enforced():
    s = Settings(api_key=TEST_KEY, max_concurrency=2)
    state = {"cur": 0, "max": 0}

    async def handler(request):
        state["cur"] += 1
        state["max"] = max(state["max"], state["cur"])
        await asyncio.sleep(0.02)
        state["cur"] -= 1
        return httpx.Response(200, json=ok_body())

    async def go():
        async with AbbyClient(s, transport=httpx.MockTransport(handler)) as c:
            await asyncio.gather(*(c.complete(system="s", text="t") for _ in range(7)))
            return c.max_in_flight
    max_in_flight = asyncio.run(go())
    assert state["max"] == 2 and max_in_flight == 2


def test_usage_missing_is_none():
    u = extract_usage({"choices": []})
    assert u.input_tokens is None and not u.reported


def test_parse_retry_after():
    assert parse_retry_after("3") == 3.0 and parse_retry_after(None) is None
    assert parse_retry_after("999") == 60.0 and parse_retry_after("garbage") is None


def test_client_not_open_raises(s):
    c = AbbyClient(s)
    with pytest.raises(RuntimeError):
        asyncio.run(c.complete(system="s", text="t"))
