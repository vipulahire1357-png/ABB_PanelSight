import asyncio
import json
import threading
import time

import pytest

from panelsight.prompts.templates import build_observe_prompt
from panelsight.providers.base import (AuthenticationError, ProviderResponse, RateLimitError, TransientProviderError,
                                       Usage, VisionProvider, VisionRequest)
from panelsight.providers.capabilities import ProviderCapabilities
from panelsight.verification.runner import VerificationRunner
from tests.conftest import make_settings


def ok_text(marks):
    return json.dumps({"observations": [{"mark": m, "status": "READABLE", "detected_label": f"L{m}",
                                         "terminal_label": None, "orientation": "UPRIGHT", "issue": None} for m in marks]})


class ScriptedProvider(VisionProvider):
    """behaviour(crop_id, attempt) -> ProviderResponse text or raises."""
    name = "scripted"

    def __init__(self, behaviour, delay=0.0):
        self.behaviour = behaviour
        self.delay = delay
        self.calls = {}
        self.in_flight = 0
        self.max_in_flight = 0
        self.log = []

    @property
    def model(self):
        return "scripted"

    @property
    def capabilities(self):
        return ProviderCapabilities(False, True, False, False, False, False, True)

    async def generate(self, req, cache_handle=None):
        n = self.calls[req.crop_id] = self.calls.get(req.crop_id, 0) + 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            d = self.delay(req.crop_id) if callable(self.delay) else self.delay
            if d:
                await asyncio.sleep(d)
            self.log.append((req.crop_id, n, time.monotonic()))
            return ProviderResponse(text=self.behaviour(req, n), usage=Usage(), model="scripted")
        finally:
            self.in_flight -= 1


def reqs(n, marks=(1, 2)):
    return [VisionRequest(request_id=f"r{i}", correlation_id=f"c{i}", crop_id=f"crop_{i:03d}", image_id="image_001",
                          image_source_path="x", roi_type="lower_terminal_row", kind="observe", image_bytes=b"x",
                          mime_type="image/png", prompt=build_observe_prompt("", "lower_terminal_row", list(marks)),
                          expected_marks=list(marks)) for i in range(n)]


def run(provider, requests, settings, **kw):
    return asyncio.run(VerificationRunner(provider, settings, **kw).run(requests))


def test_concurrency_limit_and_deterministic_order(tmp_path):
    s = make_settings(tmp_path, max_concurrency=3)
    p = ScriptedProvider(lambda r, n: ok_text(r.expected_marks), delay=lambda cid: 0.05 if int(cid[-3:]) % 2 else 0.01)
    out = run(p, reqs(10), s)
    assert p.max_in_flight <= 3 and p.max_in_flight >= 2
    assert [o.request.crop_id for o in out] == [f"crop_{i:03d}" for i in range(10)]
    assert all(o.ok for o in out)


def test_timeout_is_retried_then_fails_closed(tmp_path):
    s = make_settings(tmp_path, request_timeout_s=0.05, max_retries=2)
    p = ScriptedProvider(lambda r, n: ok_text(r.expected_marks), delay=1.0)
    out = run(p, reqs(1), s)
    assert out[0].status == "TIMEOUT" and out[0].attempts == 3 and out[0].issue_code == "REQUEST_TIMEOUT"


def test_rate_limit_respects_retry_after(tmp_path):
    s = make_settings(tmp_path, max_retries=3)

    def beh(r, n):
        if n == 1:
            raise RateLimitError("429", retry_after=0.2)
        return ok_text(r.expected_marks)
    p = ScriptedProvider(beh)
    t0 = time.monotonic()
    out = run(p, reqs(1), s)
    assert out[0].ok and out[0].attempts == 2 and time.monotonic() - t0 >= 0.2 and out[0].retry_delay_s >= 0.2


def test_auth_error_not_retried(tmp_path):
    s = make_settings(tmp_path, max_retries=5)

    def beh(r, n):
        raise AuthenticationError("401")
    out = run(ScriptedProvider(beh), reqs(1), s)
    assert out[0].status == "FAILED" and out[0].attempts == 1


def test_transient_retry_limit(tmp_path):
    s = make_settings(tmp_path, max_retries=2)

    def beh(r, n):
        raise TransientProviderError("503")
    p = ScriptedProvider(beh)
    out = run(p, reqs(1), s)
    assert out[0].status == "FAILED" and out[0].attempts == 3 and p.calls["crop_000"] == 3


def test_invalid_response_retried_once_then_rejected(tmp_path):
    s = make_settings(tmp_path, invalid_response_retries=1)
    p = ScriptedProvider(lambda r, n: '{"observations": [')
    out = run(p, reqs(1), s)
    assert out[0].status == "INVALID_RESPONSE" and out[0].attempts == 2


def test_invalid_then_valid_recovers(tmp_path):
    s = make_settings(tmp_path, invalid_response_retries=1)
    p = ScriptedProvider(lambda r, n: "garbage" if n == 1 else ok_text(r.expected_marks))
    assert run(p, reqs(1), s)[0].ok


def test_cancellation(tmp_path):
    s = make_settings(tmp_path, max_concurrency=1)
    ev = threading.Event()
    p = ScriptedProvider(lambda r, n: ok_text(r.expected_marks), delay=0.3)
    threading.Timer(0.1, ev.set).start()
    out = run(p, reqs(4), s, cancel_event=ev)
    assert all(o.status == "CANCELLED" for o in out)


def test_deadline_exceeded(tmp_path):
    s = make_settings(tmp_path, inspection_deadline_s=0.2, backoff_base_s=5, backoff_max_s=10, max_retries=3)

    def beh(r, n):
        raise TransientProviderError("503")
    out = run(ScriptedProvider(beh), reqs(1), s)
    assert out[0].status == "DEADLINE_EXCEEDED"


def test_queue_bound(tmp_path):
    s = make_settings(tmp_path, max_queue_size=2)
    with pytest.raises(ValueError, match="MAX_QUEUE_SIZE"):
        run(ScriptedProvider(lambda r, n: ok_text(r.expected_marks)), reqs(3), s)


def test_permit_not_held_during_backoff(tmp_path):
    """With concurrency 1, crop B must complete while crop A sleeps in backoff."""
    s = make_settings(tmp_path, max_concurrency=1, backoff_base_s=0.4, backoff_max_s=0.4, max_retries=1)

    def beh(r, n):
        if r.crop_id == "crop_000" and n == 1:
            raise TransientProviderError("503")
        return ok_text(r.expected_marks)
    p = ScriptedProvider(beh)
    out = run(p, reqs(2), s)
    assert all(o.ok for o in out)
    t_b = next(t for cid, n, t in p.log if cid == "crop_001")
    t_a2 = next(t for cid, n, t in p.log if cid == "crop_000" and n == 2)
    assert t_b < t_a2


def test_failed_request_never_ok(tmp_path):
    s = make_settings(tmp_path, max_retries=0)

    def beh(r, n):
        raise TransientProviderError("boom")
    out = run(ScriptedProvider(beh), reqs(3), s)
    assert not any(o.ok for o in out) and all(o.response is None for o in out)
