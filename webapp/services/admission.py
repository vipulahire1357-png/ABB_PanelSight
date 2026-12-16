"""Process-wide admission for synchronous web perception requests."""
from contextlib import contextmanager
import os
import threading

from ..observability import measure

_lock = threading.Lock()
_gate = None
_limit = None


class AdmissionTimeout(RuntimeError):
    pass


@contextmanager
def admit(limit):
    global _gate, _limit
    with _lock:
        if _gate is None:
            _gate = threading.BoundedSemaphore(limit)
            _limit = limit
        if limit != _limit:
            raise RuntimeError("The process admission limit cannot change while running.")
        gate = _gate
    timeout = float(os.environ.get("PANELSIGHT_ABBY_QUEUE_TIMEOUT_S", "30"))
    if not 0 < timeout <= 300:
        raise ValueError("Invalid ABBY queue timeout.")
    with measure("abby_queue"):
        acquired = gate.acquire(timeout=timeout)
    if not acquired:
        raise AdmissionTimeout("Inspection capacity is busy. Retry shortly.")
    try:
        yield
    finally:
        gate.release()
