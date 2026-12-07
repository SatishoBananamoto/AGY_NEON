"""Generic OpenAI-compatible HTTP provider (xAI/Grok, OpenRouter, DeepSeek, local vLLM/Ollama)."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional

import requests

from ..models import ModelCatalog
from .base import BaseProvider, LLMRequest, LLMResponse, ProviderError, TokenUsage


class OpenAICompatProvider(BaseProvider):
    name = "openai_compat"

    def __init__(
        self,
        catalog: ModelCatalog,
        *,
        name: str = "openai_compat",
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        api_key_env: str = "OPENAI_COMPAT_API_KEY",
        base_url_env: str = "OPENAI_COMPAT_BASE_URL",
    ) -> None:
        self.catalog = catalog
        self.name = name
        self._base_url = base_url
        self._api_key = api_key
        self._api_key_env = api_key_env
        self._base_url_env = base_url_env

    def _key(self) -> str:
        return self._api_key or os.environ.get(self._api_key_env, "")

    def _url(self) -> str:
        return (self._base_url or os.environ.get(self._base_url_env, "")).rstrip("/")

    def is_configured(self) -> bool:
        return bool(self._url() and self._key())

    def generate(self, req: LLMRequest) -> LLMResponse:
        base = self._url()
        key = self._key()
        if not base or not key:
            raise ProviderError(
                self.name,
                f"Set {self._base_url_env} and {self._api_key_env} to use {self.name}",
                code="missing_key",
            )

        url = f"{base}/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        payload: Dict[str, Any] = {
            "model": req.model_id,
            "messages": [
                {"role": "system", "content": req.system_prompt},
                {"role": "user", "content": req.user_prompt},
            ],
            "max_tokens": max(64, int(req.max_output_tokens)),
        }
        if req.temperature is not None:
            payload["temperature"] = float(req.temperature)
        if req.reasoning_effort and req.reasoning_effort not in ("off", "none"):
            payload["reasoning_effort"] = req.reasoning_effort

        t0 = time.monotonic()
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=req.timeout_s)
            if resp.status_code == 400 and "reasoning_effort" in resp.text.lower():
                payload.pop("reasoning_effort", None)
                resp = requests.post(url, headers=headers, json=payload, timeout=req.timeout_s)
        except requests.RequestException as exc:
            raise ProviderError(self.name, f"Network error: {exc}", code="network", retryable=True) from exc

        latency_ms = int((time.monotonic() - t0) * 1000)
        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:400]}",
                code=f"http_{resp.status_code}",
                retryable=resp.status_code in (429, 500, 502, 503),
            )

        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = str(msg.get("content") or "").strip()
        raw_usage = data.get("usage") or {}
        input_tokens = int(raw_usage.get("prompt_tokens", 0))
        output_tokens = int(raw_usage.get("completion_tokens", 0))
        reasoning_tokens = int((raw_usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0))

        cost = self.catalog.compute_cost_usd(
            req.model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            reasoning_included_in_output=True,
            provider_hint=self.name,
        )
        return LLMResponse(
            text=text,
            provider=self.name,
            model_id=data.get("model", req.model_id),
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                reasoning_included_in_output=True,
                cost_usd=cost,
            ),
            latency_ms=latency_ms,
            raw_stop_reason=str(choice.get("finish_reason", "stop")),
        )
