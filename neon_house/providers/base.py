"""Base provider interface and normalized token/cost telemetry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


class ProviderError(RuntimeError):
    """Raised when a model provider call fails."""

    def __init__(self, provider: str, message: str, *, code: str = "provider_error", retryable: bool = False) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.code = code
        self.retryable = retryable


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    reasoning_included_in_output: bool = True
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "reasoning_included_in_output": self.reasoning_included_in_output,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "cost_usd": round(self.cost_usd, 8),
        }


@dataclass
class LLMRequest:
    system_prompt: str
    user_prompt: str
    model_id: str
    reasoning_effort: str = "medium"
    max_output_tokens: int = 600
    temperature: Optional[float] = 0.7
    timeout_s: float = 60.0
    cached_context: Optional[str] = None
    messages: Optional[list] = None  # optional multi-turn messages [{"role":"user"|"assistant","content":"..."}]
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str
    provider: str
    model_id: str
    reasoning_effort: str
    usage: TokenUsage
    latency_ms: int
    raw_stop_reason: str = "stop"
    thinking_excerpt: str = ""


class BaseProvider(ABC):
    """Abstract base for all LLM platforms (Anthropic, OpenAI, Gemini, Factory, Mock)."""

    name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials/binary required for this provider are available."""

    @abstractmethod
    def generate(self, req: LLMRequest) -> LLMResponse:
        """Execute one model completion and return normalized text + token usage."""
