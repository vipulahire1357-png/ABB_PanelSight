import asyncio
from types import SimpleNamespace

import pytest

from panelsight.providers import AbbyFirstProvider
from panelsight.providers.base import AuthenticationError, ProviderResponse, TransientProviderError, Usage


class FakeProvider:
    name = 'abby'
    model = 'abby-model'
    capabilities = SimpleNamespace(as_dict=lambda: {})

    def __init__(self, error=None): self.error, self.calls = error, 0
    async def generate(self, request, cache_handle=None):
        self.calls += 1
        if self.error: raise self.error
        return ProviderResponse('ok', Usage(), self.model)
    async def aclose(self): pass


class FakeGemini(FakeProvider):
    name = 'gemini'
    model = 'native-gemini-model'


def request(): return SimpleNamespace(request_id='test-1')


def test_transient_abby_failure_falls_back_after_retry_threshold():
    s = SimpleNamespace(max_retries=0)
    abby, gemini = FakeProvider(TransientProviderError('503')), FakeGemini()
    provider = AbbyFirstProvider(s, abby, gemini)
    result = asyncio.run(provider.generate(request()))
    assert result.model == 'native-gemini-model'
    assert 'provider_failover:abby_to_gemini' in result.notes
    assert provider.failover_events[0]['to'] == 'gemini'


def test_abby_auth_failure_never_falls_back():
    provider = AbbyFirstProvider(SimpleNamespace(max_retries=0), FakeProvider(AuthenticationError('401')), FakeGemini())
    with pytest.raises(AuthenticationError): asyncio.run(provider.generate(request()))
