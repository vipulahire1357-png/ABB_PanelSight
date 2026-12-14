"""Vision providers. Selection is explicit; there is never a silent fallback between providers."""
from .base import VisionProvider, VisionRequest, ProviderResponse, Usage  # noqa: F401


def create_provider(settings, **kwargs) -> "VisionProvider":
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
