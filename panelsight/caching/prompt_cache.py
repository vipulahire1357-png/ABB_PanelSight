"""Context cache manager.

Cache identity = SHA-256 over (provider, model, prompt version, static-rules hash, reference hash,
reference-context hash). Any change to these invalidates the entry. Entries expire by TTL.
The manager never pads prompts to reach provider minimums; below-threshold prefixes simply run uncached
(implicit provider caching may still apply and is recorded from usage metadata when exposed).
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from ..utils.fsutil import canonical_json, sha256_text

log = logging.getLogger("panelsight.cache")


@dataclass
class CacheEntry:
    key: str
    handle: Any                  # provider handle, e.g. Gemini cachedContents name
    created_at: float
    expires_at: float
    scope: str                   # e.g. reference id, for scoped invalidation


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    creates: int = 0
    create_failures: int = 0
    invalidations: int = 0
    skipped_reasons: list[str] = field(default_factory=list)
    cached_tokens_reported: int = 0

    def as_dict(self) -> dict:
        return {"hits": self.hits, "misses": self.misses, "creates": self.creates,
                "create_failures": self.create_failures, "invalidations": self.invalidations,
                "skipped_reasons": sorted(set(self.skipped_reasons)),
                "cached_tokens_reported": self.cached_tokens_reported}


def cache_key(provider: str, model: str, prompt_version: str, rules_hash: str, reference_hash: str,
              context_hash: str) -> str:
    return sha256_text(canonical_json({"provider": provider, "model": model, "prompt_version": prompt_version,
                                       "rules_hash": rules_hash, "reference_hash": reference_hash,
                                       "context_hash": context_hash}))


class ContextCacheManager:
    def __init__(self, ttl_s: float = 3600.0, refresh_margin_s: float = 60.0,
                 clock: Callable[[], float] = time.monotonic):
        self.ttl_s = ttl_s
        self.refresh_margin_s = refresh_margin_s
        self.clock = clock
        self._entries: dict[str, CacheEntry] = {}
        self._lock = asyncio.Lock()
        self.stats = CacheStats()

    def get(self, key: str) -> Optional[CacheEntry]:
        e = self._entries.get(key)
        if e is None:
            return None
        if self.clock() >= e.expires_at - self.refresh_margin_s:
            self._entries.pop(key, None)
            return None
        return e

    async def get_or_create(self, key: str, scope: str,
                            create: Callable[[], Awaitable[Optional[Any]]],
                            delete: Optional[Callable[[Any], Awaitable[None]]] = None) -> Optional[Any]:
        async with self._lock:
            e = self.get(key)
            if e:
                self.stats.hits += 1
                return e.handle
            self.stats.misses += 1
            # invalidate stale entries of the same scope (model/rules/reference revision changed)
            for k in [k for k, v in self._entries.items() if v.scope == scope and k != key]:
                old = self._entries.pop(k)
                self.stats.invalidations += 1
                if delete:
                    try:
                        await delete(old.handle)
                    except Exception as exc:  # deletion failure is non-fatal; TTL will expire it
                        log.warning("cache delete failed: %s", exc)
            try:
                handle = await create()
            except Exception as exc:
                self.stats.create_failures += 1
                self.stats.skipped_reasons.append(f"create_failed:{type(exc).__name__}")
                log.warning("context cache creation failed, continuing uncached: %s", exc)
                return None
            if handle is None:
                return None
            now = self.clock()
            self._entries[key] = CacheEntry(key, handle, now, now + self.ttl_s, scope)
            self.stats.creates += 1
            return handle

    def invalidate_scope(self, scope: str) -> int:
        keys = [k for k, v in self._entries.items() if v.scope == scope]
        for k in keys:
            self._entries.pop(k)
        self.stats.invalidations += len(keys)
        return len(keys)

    def record_usage(self, cached_tokens: Optional[int]) -> None:
        if cached_tokens:
            self.stats.cached_tokens_reported += int(cached_tokens)

    def handles(self) -> list[Any]:
        return [e.handle for e in self._entries.values()]
