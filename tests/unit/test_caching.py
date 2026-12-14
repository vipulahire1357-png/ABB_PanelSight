import asyncio

from panelsight.caching.prompt_cache import ContextCacheManager, cache_key
from panelsight.prompts.templates import RULES_HASH, build_observe_prompt
from panelsight.providers.gemini import NativeGeminiVisionProvider
from tests.conftest import make_settings
from tests.fixtures.fake_genai import FakeClient, types


def test_cache_key_invalidation_inputs():
    base = cache_key("gemini", "m1", "v1", RULES_HASH, "refhash", "ctx")
    assert base == cache_key("gemini", "m1", "v1", RULES_HASH, "refhash", "ctx")
    assert base != cache_key("gemini", "m2", "v1", RULES_HASH, "refhash", "ctx")
    assert base != cache_key("gemini", "m1", "v2", RULES_HASH, "refhash", "ctx")
    assert base != cache_key("gemini", "m1", "v1", "otherrules", "refhash", "ctx")
    assert base != cache_key("gemini", "m1", "v1", RULES_HASH, "refhash2", "ctx")


def test_get_or_create_hit_ttl_and_scope_invalidation():
    now = [0.0]
    m = ContextCacheManager(ttl_s=100, refresh_margin_s=10, clock=lambda: now[0])
    created, deleted = [], []

    async def create():
        created.append(1)
        return f"h{len(created)}"

    async def delete(h):
        deleted.append(h)

    async def go():
        assert await m.get_or_create("k1", "ref", create, delete) == "h1"
        assert await m.get_or_create("k1", "ref", create, delete) == "h1"
        now[0] = 95  # within refresh margin -> expired
        assert await m.get_or_create("k1", "ref", create, delete) == "h2"
        assert await m.get_or_create("k2", "ref", create, delete) == "h3"   # new revision invalidates old
    asyncio.run(go())
    assert m.stats.hits == 1 and m.stats.creates == 3 and deleted == ["h2"]


def test_create_failure_falls_back_to_uncached():
    m = ContextCacheManager()

    async def create():
        raise RuntimeError("unsupported model")
    assert asyncio.run(m.get_or_create("k", "s", create)) is None
    assert m.stats.create_failures == 1


def _gem(tmp_path, client, **over):
    s = make_settings(tmp_path, vision_provider="gemini", gemini_api_key="k" * 20, gemini_model="test-model",
                      allow_external_image_processing=True, **over)
    return NativeGeminiVisionProvider(s, client=client, types_module=types)


def test_gemini_explicit_cache_skipped_below_minimum(tmp_path):
    c = FakeClient(prefix_tokens=500)
    p = _gem(tmp_path, c, gemini_explicit_cache=True, gemini_cache_min_tokens=4096)
    m = ContextCacheManager()
    h = asyncio.run(p.prepare_cache(build_observe_prompt("ctx", "upper_terminal_row", [1]), "REF", "hash", m))
    assert h is None and not c.caches_created
    assert any("below_minimum" in r for r in m.stats.skipped_reasons)


def test_gemini_explicit_cache_created_and_used(tmp_path):
    c = FakeClient(prefix_tokens=5000)
    p = _gem(tmp_path, c, gemini_explicit_cache=True, gemini_cache_min_tokens=4096)
    m = ContextCacheManager()
    prompt = build_observe_prompt("ctx", "upper_terminal_row", [1])
    h = asyncio.run(p.prepare_cache(prompt, "REF", "hash", m))
    assert h == "cachedContents/1"
    assert c.caches_created[0][1].kw["system_instruction"] == prompt.system_text
    assert c.caches_created[0][1].kw["ttl"].endswith("s")
    h2 = asyncio.run(p.prepare_cache(prompt, "REF", "hash", m))
    assert h2 == h and len(c.caches_created) == 1


def test_gemini_cache_disabled_by_default(tmp_path):
    c = FakeClient()
    p = _gem(tmp_path, c)
    m = ContextCacheManager()
    assert asyncio.run(p.prepare_cache(build_observe_prompt("", "general", [1]), "R", "h", m)) is None
    assert not c.caches_created
