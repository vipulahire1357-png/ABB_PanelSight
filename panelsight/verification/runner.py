"""Asynchronous, bounded, cancellable verification of independent crops.

- One shared provider client; bounded asyncio.Queue feeding a worker pool.
- asyncio.Semaphore(MAX_CONCURRENCY) is held ONLY during the provider call (never during backoff).
- Per-request timeout, overall inspection deadline, exponential backoff with jitter, Retry-After,
  shared rate-limit pause, cooperative cancellation (threading.Event from the UI).
- Only transient failures are retried. Auth / invalid request / unsupported model are not retried.
- Malformed model output is retried at most INVALID_RESPONSE_RETRIES times, then fails closed.
- Results are returned in the original request order (deterministic).
"""
from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..providers.base import ProviderError, ProviderTimeout, RateLimitError, Usage, VisionProvider, VisionRequest
from .schema import InvalidModelResponse, parse_detections, parse_observations

log = logging.getLogger("panelsight.runner")


@dataclass
class CropOutcome:
    index: int
    request: VisionRequest
    status: str                    # OK | INVALID_RESPONSE | FAILED | TIMEOUT | RATE_LIMITED | CANCELLED | DEADLINE_EXCEEDED
    response: Any = None
    error: Optional[str] = None
    issue_code: Optional[str] = None
    attempts: int = 0
    latency_s: float = 0.0
    queue_wait_s: float = 0.0
    retry_delay_s: float = 0.0
    usage: Usage = field(default_factory=Usage)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "OK"


class _Cancelled(Exception):
    pass


class VerificationRunner:
    def __init__(self, provider: VisionProvider, settings, cache_manager=None,
                 cancel_event: Optional[threading.Event] = None,
                 progress_cb: Optional[Callable[[int, int, CropOutcome], None]] = None,
                 rng: Optional[random.Random] = None):
        self.p = provider
        self.s = settings
        self.cache = cache_manager
        self.cancel_event = cancel_event or threading.Event()
        self.progress_cb = progress_cb
        self.rng = rng or random.Random()
        self._pause_until = 0.0
        self.max_in_flight = 0
        self._in_flight = 0

    def _cancelled(self) -> bool:
        return self.cancel_event.is_set()

    async def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while True:
            if self._cancelled():
                raise _Cancelled()
            left = end - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(0.05, left))

    async def _call(self, req: VisionRequest, timeout: float, cache_handle: Any):
        task = asyncio.create_task(self.p.generate(req, cache_handle))
        end = time.monotonic() + timeout
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=min(0.05, max(0.0, end - time.monotonic())))
                if task in done:
                    return task.result()
                if self._cancelled():
                    raise _Cancelled()
                if time.monotonic() >= end:
                    raise ProviderTimeout(f"request exceeded {timeout:.1f}s")
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass

    async def _process(self, idx: int, req: VisionRequest, enqueued: float, sem: asyncio.Semaphore,
                       deadline: float, cache_handles: dict) -> CropOutcome:
        out = CropOutcome(index=idx, request=req, status="FAILED")
        transient_retries = 0
        invalid_retries = 0
        queue_wait: Optional[float] = None
        try:
            while True:
                if self._cancelled():
                    raise _Cancelled()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    out.status, out.issue_code, out.error = "DEADLINE_EXCEEDED", "DEADLINE_EXCEEDED", "inspection deadline exceeded"
                    return out
                pause = self._pause_until - time.monotonic()
                if pause > 0:
                    await self._sleep(min(pause, remaining))
                err: Optional[BaseException] = None
                resp = None
                async with sem:
                    if queue_wait is None:
                        queue_wait = time.monotonic() - enqueued
                    self._in_flight += 1
                    self.max_in_flight = max(self.max_in_flight, self._in_flight)
                    out.attempts += 1
                    t0 = time.monotonic()
                    try:
                        resp = await self._call(req, min(self.s.request_timeout_s, max(0.01, deadline - t0)),
                                                cache_handles.get(req.cache_scope))
                    except ProviderError as e:
                        err = e
                    finally:
                        self._in_flight -= 1
                        out.latency_s += time.monotonic() - t0
                # ---- permit released: parsing and backoff happen outside the semaphore ----
                if err is None:
                    out.usage = resp.usage
                    out.notes.extend(resp.notes)
                    if self.cache is not None:
                        self.cache.record_usage(resp.usage.cached_tokens)
                    try:
                        out.response = (parse_detections(resp.text) if req.kind == "propose"
                                        else parse_observations(resp.text, req.expected_marks))
                        out.status, out.error, out.issue_code = "OK", None, None
                        return out
                    except InvalidModelResponse as e:
                        log.warning("invalid model response crop=%s cid=%s: %s", req.crop_id, req.correlation_id, e)
                        out.error = f"invalid model response: {e}"
                        if invalid_retries < self.s.invalid_response_retries:
                            invalid_retries += 1
                            continue
                        out.status, out.issue_code = "INVALID_RESPONSE", "INVALID_MODEL_RESPONSE"
                        return out
                out.error = str(err)
                if not getattr(err, "transient", False) or transient_retries >= self.s.max_retries:
                    out.status = ("TIMEOUT" if isinstance(err, ProviderTimeout)
                                  else "RATE_LIMITED" if isinstance(err, RateLimitError) else "FAILED")
                    out.issue_code = getattr(err, "issue", "PROVIDER_ERROR")
                    return out
                transient_retries += 1
                base = min(self.s.backoff_max_s, self.s.backoff_base_s * (2 ** (transient_retries - 1)))
                delay = base * (0.5 + 0.5 * self.rng.random())
                if isinstance(err, RateLimitError) and err.retry_after is not None:
                    delay = max(delay, err.retry_after)
                    self._pause_until = max(self._pause_until, time.monotonic() + err.retry_after)
                if delay >= deadline - time.monotonic():
                    out.status, out.issue_code = "DEADLINE_EXCEEDED", "DEADLINE_EXCEEDED"
                    out.error = f"{err} (retry would exceed inspection deadline)"
                    return out
                log.info("retry %d crop=%s cid=%s in %.2fs: %s", transient_retries, req.crop_id,
                         req.correlation_id, delay, err)
                out.retry_delay_s += delay
                await self._sleep(delay)
        except _Cancelled:
            out.status, out.issue_code, out.error = "CANCELLED", "CANCELLED", "cancelled by operator"
            return out
        finally:
            out.queue_wait_s = queue_wait or 0.0

    async def run(self, requests: list[VisionRequest], cache_handles: Optional[dict] = None) -> list[CropOutcome]:
        if not requests:
            return []
        if len(requests) > self.s.max_queue_size:
            raise ValueError(f"{len(requests)} requests exceed MAX_QUEUE_SIZE={self.s.max_queue_size}")
        cache_handles = cache_handles or {}
        deadline = time.monotonic() + self.s.inspection_deadline_s
        queue: asyncio.Queue = asyncio.Queue(maxsize=max(1, min(self.s.max_queue_size, self.s.max_concurrency * 2)))
        sem = asyncio.Semaphore(self.s.max_concurrency)
        results: list[Optional[CropOutcome]] = [None] * len(requests)
        n_workers = min(len(requests), self.s.max_concurrency * 2)
        done_count = 0

        async def producer():
            for i, r in enumerate(requests):
                await queue.put((i, r, time.monotonic()))
            for _ in range(n_workers):
                await queue.put(None)

        async def worker():
            nonlocal done_count
            while True:
                item = await queue.get()
                if item is None:
                    return
                i, r, enq = item
                res = await self._process(i, r, enq, sem, deadline, cache_handles)
                results[i] = res
                done_count += 1
                if self.progress_cb:
                    try:
                        self.progress_cb(done_count, len(requests), res)
                    except Exception:  # UI callback errors must not break inspection
                        log.exception("progress callback failed")

        await asyncio.gather(producer(), *[worker() for _ in range(n_workers)])
        return [r for r in results if r is not None]
