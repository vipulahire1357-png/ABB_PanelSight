"""Minimal stand-in for the google-genai SDK surface used by NativeGeminiVisionProvider (tests only)."""
from types import SimpleNamespace


class _Cfg:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.kw = kw


class types:  # noqa: N801 - mimic module
    GenerateContentConfig = _Cfg
    ThinkingConfig = _Cfg
    CreateCachedContentConfig = _Cfg

    class Part:
        @staticmethod
        def from_text(text):
            return {"text": text}

        @staticmethod
        def from_bytes(data, mime_type):
            return {"bytes": len(data), "mime_type": mime_type}


class APIError(Exception):
    def __init__(self, code, msg="err"):
        super().__init__(msg)
        self.code = code


class FakeClient:
    def __init__(self, text='{"observations": []}', tokens=100, error=None, prefix_tokens=5000):
        self.calls = []
        self.caches_created = []
        self.deleted = []
        outer = self

        class Models:
            async def generate_content(self, model, contents, config):
                outer.calls.append({"model": model, "contents": contents, "config": config})
                if error:
                    raise error
                um = SimpleNamespace(prompt_token_count=tokens, candidates_token_count=20,
                                     cached_content_token_count=(tokens - 10 if getattr(config, "cached_content", None) else 0),
                                     thoughts_token_count=3, total_token_count=tokens + 23)
                return SimpleNamespace(text=text, usage_metadata=um)

            async def count_tokens(self, model, contents):
                return SimpleNamespace(total_tokens=prefix_tokens)

        class Caches:
            async def create(self, model, config):
                name = f"cachedContents/{len(outer.caches_created) + 1}"
                outer.caches_created.append((model, config))
                return SimpleNamespace(name=name)

            async def delete(self, name):
                outer.deleted.append(name)

        self.aio = SimpleNamespace(models=Models(), caches=Caches())
