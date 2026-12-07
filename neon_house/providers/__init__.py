"""Provider registry for multi-platform execution."""

from __future__ import annotations

from typing import Dict

from ..env_loader import load_local_env
from ..models import ModelCatalog
from .anthropic_api import AnthropicProvider
from .base import BaseProvider, ProviderError
from .factory_droid import FactoryDroidProvider
from .gemini_api import GeminiProvider
from .mock import SmartMockProvider
from .openai_api import OpenAIProvider
from .openai_compat import OpenAICompatProvider


class ProviderRegistry:
    """Resolves provider names (anthropic, openai, gemini, factory_droid, openai_compat, mock)."""

    def __init__(self, catalog: ModelCatalog, *, force_mock: bool = False) -> None:
        load_local_env()
        self.catalog = catalog
        self.force_mock = force_mock
        self._mock = SmartMockProvider(catalog)
        self._providers: Dict[str, BaseProvider] = {
            "anthropic": AnthropicProvider(catalog),
            "openai": OpenAIProvider(catalog),
            "gemini": GeminiProvider(catalog),
            "google": GeminiProvider(catalog),
            "factory_droid": FactoryDroidProvider(catalog),
            "factory": FactoryDroidProvider(catalog),
            "openai_compat": OpenAICompatProvider(catalog),
            "xai": OpenAICompatProvider(
                catalog,
                name="xai",
                base_url="https://api.x.ai/v1",
                api_key_env="XAI_API_KEY",
                base_url_env="XAI_BASE_URL",
            ),
            "mock": self._mock,
        }

    def get(self, provider_name: str) -> BaseProvider:
        if self.force_mock:
            return self._mock
        key = (provider_name or "mock").lower()
        if key not in self._providers:
            raise ProviderError(key, f"Unknown provider '{provider_name}'", code="unknown_provider")
        return self._providers[key]

    def status_report(self) -> Dict[str, bool]:
        seen = {}
        for name in ("anthropic", "openai", "gemini", "factory_droid", "openai_compat", "xai", "mock"):
            seen[name] = self._providers[name].is_configured()
        return seen
