"""Bounded, non-sensitive operational measurements."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from functools import lru_cache
import json
import logging
import re
import time
import uuid

from inspection_engine.redaction import redact

_request_id = ContextVar("panelsight_request_id", default=None)
_timings = ContextVar("panelsight_timings", default=None)
logger = logging.getLogger("panelsight.operations")

@lru_cache(maxsize=1)
def _secrets():
    from inspection_engine import load_settings
    return load_settings().secrets()


class StructuredFormatter(logging.Formatter):
    def format(self, record):
        # Exception text and arbitrary record attributes may contain evidence or secrets.
        message = redact(record.getMessage(), _secrets())
        message = re.sub(r"(/[^\s?'\"<>]*)\?[^\s'\"<>]*", r"\1?[redacted]", message)
        return json.dumps({"level": record.levelname, "logger": record.name,
                           "message": message, "request_id": _request_id.get(),
                           **{k: getattr(record, k) for k in ("stage", "duration_ms", "outcome")
                              if hasattr(record, k)}})


@contextmanager
def measure(stage):
    started = time.perf_counter()
    outcome = "ok"
    try:
        yield
    except BaseException:
        outcome = "error"
        raise
    finally:
        elapsed = (time.perf_counter() - started) * 1000
        timings = _timings.get()
        if timings is not None:
            timings[stage] = timings.get(stage, 0) + elapsed
        logger.info("operation", extra={"stage": stage, "duration_ms": round(elapsed, 3), "outcome": outcome})


def measured(stage):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with measure(stage):
                return function(*args, **kwargs)
        return wrapped
    return decorate


class TimingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ident = str(uuid.uuid4())
        id_token = _request_id.set(ident)
        timings = {}
        time_token = _timings.set(timings)
        try:
            with measure("request"):
                response = self.get_response(request)
            response["X-Request-ID"] = ident
            response["Server-Timing"] = ", ".join(
                f"{name};dur={value:.2f}" for name, value in sorted(timings.items()))
            return response
        finally:
            _timings.reset(time_token)
            _request_id.reset(id_token)
