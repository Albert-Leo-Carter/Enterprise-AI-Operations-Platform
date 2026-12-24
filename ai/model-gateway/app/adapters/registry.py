"""Provider Adapter factory registry covering all 8 enterprise providers + offline Mock."""

from __future__ import annotations

from app.adapters.base import ProviderAdapter
from app.adapters.claude import ClaudeAdapter
from app.adapters.gemini import GeminiAdapter
from app.adapters.mock import MockProviderAdapter
from app.adapters.ollama import OllamaAdapter
from app.adapters.openai_family import (
    DeepSeekAdapter,
    OpenAIAdapter,
    OpenAICompatibleAdapter,
    QwenAdapter,
    VLLMAdapter,
)
from app.core.errors import ValidationGatewayError

_ADAPTERS: dict[str, ProviderAdapter] = {
    "openai": OpenAIAdapter(),
    "openai_compatible": OpenAICompatibleAdapter(),
    "qwen": QwenAdapter(),
    "deepseek": DeepSeekAdapter(),
    "gemini": GeminiAdapter(),
    "claude": ClaudeAdapter(),
    "vllm": VLLMAdapter(),
    "ollama": OllamaAdapter(),
    "mock": MockProviderAdapter(),
}

SUPPORTED_PROVIDER_TYPES: frozenset[str] = frozenset(_ADAPTERS.keys())


def get_provider_adapter(provider_type: str) -> ProviderAdapter:
    key = (provider_type or "").strip().lower()
    adapter = _ADAPTERS.get(key)
    if adapter is None:
        raise ValidationGatewayError(
            f"Unsupported provider_type '{provider_type}'. Supported: {sorted(SUPPORTED_PROVIDER_TYPES)}"
        )
    return adapter
