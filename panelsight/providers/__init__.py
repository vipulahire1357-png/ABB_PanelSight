"""Unified provider selection. Fallback is explicit, transient-only and provenance tagged."""
from .base import VisionProvider, VisionRequest, ProviderResponse, Usage  # noqa: F401
from .base import AuthenticationError, TransientProviderError


class AbbyFirstProvider(VisionProvider):
    name = 'abby'

    def __init__(self, settings, abby, gemini=None):
        self.s, self.abby, self.gemini = settings, abby, gemini
        self._counts = {}
        self.failover_events = []
        self._fallback_request_ids = set()

    @property
    def model(self):
        return self.gemini.model if self.gemini and self._fallback_request_ids else self.abby.model

    @property
    def capabilities(self):
        return self.gemini.capabilities if self.gemini and self._fallback_request_ids else self.abby.capabilities

    @property
    def active_provider(self):
        return 'gemini' if self.gemini and self._fallback_request_ids else 'abby'

    async def generate(self, request, cache_handle=None):
        if self.gemini and self._counts.get(request.request_id, 0) > self.s.max_retries:
            return await self._fallback(request, 'Abby transient retries exhausted', cache_handle)
        try:
            return await self.abby.generate(request, cache_handle)
        except AuthenticationError:
            raise
        except TransientProviderError as exc:
            self._counts[request.request_id] = self._counts.get(request.request_id, 0) + 1
            if self.gemini and self._counts[request.request_id] > self.s.max_retries:
                return await self._fallback(request, f'{type(exc).__name__} after bounded retries', cache_handle)
            raise

    async def _fallback(self, request, reason, cache_handle):
        self.failover_events.append({'request_id': request.request_id, 'from': 'abby', 'to': 'gemini', 'reason': reason})
        self._fallback_request_ids.add(request.request_id)
        response = await self.gemini.generate(request, cache_handle)
        response.notes.append('provider_failover:abby_to_gemini')
        return response

    async def aclose(self):
        await self.abby.aclose()
        if self.gemini: await self.gemini.aclose()


def create_provider(settings, **kwargs) -> "VisionProvider":
    if settings.vision_provider in ('auto', 'abby'):
        if settings.vision_provider == 'abby':
            settings.require_provider_ready()
        if settings.abby_api_key.get_secret_value() and settings.abby_model:
            from .abby import AbbyVisionProvider
            abby_settings = settings.model_copy(update={'vision_provider': 'abby'})
            abby = AbbyVisionProvider(abby_settings, **kwargs)
            gemini = None
            if settings.enable_provider_fallback:
                if settings.gemini_api_key.get_secret_value() and settings.gemini_model and settings.allow_external_image_processing and settings.gemini_data_approval_ref:
                    from .gemini import NativeGeminiVisionProvider
                    gemini_settings = settings.model_copy(update={'vision_provider': 'gemini'})
                    gemini = NativeGeminiVisionProvider(gemini_settings)
            return AbbyFirstProvider(settings, abby, gemini)
        if settings.app_mode == 'demo':
            from .mock import MockVisionProvider
            return MockVisionProvider(settings, **kwargs)
        raise ValueError('Abby is not configured. Set ABBY_API_KEY and ABBY_MODEL, or use APP_MODE=demo for simulation.')
    settings.require_provider_ready()
    if settings.vision_provider == "mock":
        from .mock import MockVisionProvider
        return MockVisionProvider(settings, **kwargs)
    if settings.vision_provider == "abby":
        from .abby import AbbyVisionProvider
        return AbbyVisionProvider(settings, **kwargs)
    if settings.vision_provider == "gemini":
        from .gemini import NativeGeminiVisionProvider
        return NativeGeminiVisionProvider(settings, **kwargs)
    raise ValueError(f"Unknown provider {settings.vision_provider}")
