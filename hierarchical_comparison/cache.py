"""Module K - evidence-bound reuse of approved signatures.

Parsing and integrity-checking a signature is deterministic for its exact content, so a
bounded, thread-safe LRU keyed by the SHA-256 of the canonical JSON is safe to share across
inspections of the same reference version. Results are never cached here: the application
already de-duplicates comparisons by their evidence fingerprint.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from threading import Lock

from spatial_engine.schemas import sha256_json

from .signature import WiringSignature, load_signature

_LOCK = Lock()
_CACHE: "OrderedDict[str, WiringSignature]" = OrderedDict()
MAX_ENTRIES = 256


def cached_signature(data) -> WiringSignature:
    if isinstance(data, WiringSignature):
        return load_signature(data)
    if isinstance(data, (bytes, str)):
        data = json.loads(data)
    key = sha256_json(data)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    sig = load_signature(data)
    with _LOCK:
        _CACHE[key] = sig
        _CACHE.move_to_end(key)
        while len(_CACHE) > MAX_ENTRIES:
            _CACHE.popitem(last=False)
    return sig


def clear() -> None:
    with _LOCK:
        _CACHE.clear()
