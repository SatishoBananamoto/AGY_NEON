"""Direct Anthropic Messages API provider with effort / extended thinking support."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional

import requests

from ..models import ModelCatalog
from .base import BaseProvider, LLMRequest, LLMResponse, ProviderError, TokenUsage


EFFORT_BUDGET_MAP = {
    "low": 1024,
    "medium": 2048,
    "high": 4096,
    "max": 8192,
}


class AnthropicProvider(BaseProvider):
    name = "anthropic"

    def __init__(
        self,
        catalog: ModelCatalog,
        api_key: Optional[str] = None,
        base_url: str = "https://api.anthropic.com/v1/messages",
        api_version: str = "2023-06-01",
    ) -> None:
        self.catalog = catalog
        self._api_key = api_key
        self.base_url = base_url
        self.api_version = api_version

    def _key(self) -> str:
        return self._api_key or os.environ.get("ANTHROPIC_API_KEY", "")

    def is_configured(self) -> bool:
        return bool(self._key().strip())

    def _build_payload(
        self,
        req: LLMRequest,
        *,
        include_reasoning: bool = True,
        include_temperature: bool = True,
    ) -> Dict[str, Any]:
        spec = self.catalog.get(req.model_id, provider_hint="anthropic")
        effort = (req.reasoning_effort or spec.default_effort or "medium").lower()
        # Anthropic 5.5 thinking tokens count inside max_tokens: guarantee enough headroom so JSON never truncates
        min_headroom = {"low": 1400, "medium": 2400, "high": 3600, "xhigh": 4800, "max": 5600}.get(effort, 1400)
        max_tokens = max(min_headroom if spec.reasoning_mode == "anthropic_effort" else 256, int(req.max_output_tokens))

        if req.cached_context:
            system_field: Any = [
                {"type": "text", "text": req.system_prompt},
                {"type": "text", "text": req.cached_context, "cache_control": {"type": "ephemeral"}},
            ]
        else:
            system_field = req.system_prompt

        messages_field = list(req.messages) if req.messages else [{"role": "user", "content": req.user_prompt}]
        payload: Dict[str, Any] = {
            "model": req.model_id,
            "max_tokens": max_tokens,
            "system": system_field,
            "messages": messages_field,
        }

        thinking_enabled = False
        if include_reasoning and effort not in ("off", "none", "minimal"):
            if spec.reasoning_mode == "anthropic_effort":
                payload["output_config"] = {"effort": effort}
                thinking_enabled = True
            elif spec.reasoning_mode == "anthropic_thinking_budget":
                budget = EFFORT_BUDGET_MAP.get(effort, 1024)
                # Anthropic requires max_tokens > thinking.budget_tokens
                payload["max_tokens"] = max(max_tokens, budget + 512)
                payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
                thinking_enabled = True

        if include_temperature and req.temperature is not None and not thinking_enabled and spec.reasoning_mode != "anthropic_effort":
            payload["temperature"] = float(req.temperature)
        return payload

    def generate(self, req: LLMRequest) -> LLMResponse:
        key = self._key().strip()
        if not key:
            raise ProviderError(self.name, "ANTHROPIC_API_KEY is not set", code="missing_key")

        headers = {
            "x-api-key": key,
            "anthropic-version": self.api_version,
            "content-type": "application/json",
        }
        t0 = time.monotonic()
        payload = self._build_payload(req, include_reasoning=True, include_temperature=True)
        resp = self._post(headers, payload, req.timeout_s)

        # Graceful fallback if a model rejects temperature / output_config / thinking fields
        if resp.status_code == 400:
            low_err = resp.text.lower()
            if "temperature" in low_err:
                payload = self._build_payload(req, include_reasoning=True, include_temperature=False)
                resp = self._post(headers, payload, req.timeout_s)
                low_err = resp.text.lower()
            if resp.status_code == 400 and any(k in low_err for k in ("output_config", "effort", "thinking")):
                payload = self._build_payload(req, include_reasoning=False, include_temperature=False)
                resp = self._post(headers, payload, req.timeout_s)

        latency_ms = int((time.monotonic() - t0) * 1000)
        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:400]}",
                code=f"http_{resp.status_code}",
                retryable=resp.status_code in (429, 500, 502, 503, 529),
            )

        data = resp.json()
        text_parts = []
        thinking_parts = []
        for block in data.get("content", []):
            btype = block.get("type")
            if btype == "text":
                text_parts.append(block.get("text", ""))
            elif btype == "thinking":
                thinking_parts.append(block.get("thinking", ""))

        raw_usage = data.get("usage", {})
        input_tokens = int(raw_usage.get("input_tokens", 0))
        output_tokens = int(raw_usage.get("output_tokens", 0))
        cache_read = int(raw_usage.get("cache_read_input_tokens", 0))
        cache_write = int(raw_usage.get("cache_creation_input_tokens", 0))
        reasoning_tokens = int(raw_usage.get("thinking_tokens", 0))
        if reasoning_tokens == 0 and thinking_parts:
            # Estimate visible thinking portion for telemetry (already included in output_tokens)
            reasoning_tokens = max(1, len(" ".join(thinking_parts)) // 4)

        cost = self.catalog.compute_cost_usd(
            req.model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            reasoning_included_in_output=True,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            provider_hint=self.name,
        )
        return LLMResponse(
            text="\n".join(text_parts).strip(),
            provider=self.name,
            model_id=data.get("model", req.model_id),
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                reasoning_included_in_output=True,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
                cost_usd=cost,
            ),
            latency_ms=latency_ms,
            raw_stop_reason=str(data.get("stop_reason", "stop")),
            thinking_excerpt=("\n".join(thinking_parts))[:400],
        )

    def _post(self, headers: Dict[str, str], payload: Dict[str, Any], timeout_s: float) -> requests.Response:
        try:
            return requests.post(self.base_url, headers=headers, json=payload, timeout=timeout_s)
        except requests.RequestException as exc:
            raise ProviderError(self.name, f"Network error: {exc}", code="network", retryable=True) from exc
