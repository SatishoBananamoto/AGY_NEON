"""Direct OpenAI Responses API provider (with Chat Completions fallback)."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional

import requests

from ..models import ModelCatalog
from .base import BaseProvider, LLMRequest, LLMResponse, ProviderError, TokenUsage


class OpenAIProvider(BaseProvider):
    name = "openai"

    def __init__(
        self,
        catalog: ModelCatalog,
        api_key: Optional[str] = None,
        base_url: str = "https://api.openai.com/v1",
    ) -> None:
        self.catalog = catalog
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")

    def _key(self) -> str:
        return self._api_key or os.environ.get("OPENAI_API_KEY", "")

    def is_configured(self) -> bool:
        return bool(self._key().strip())

    def _build_responses_payload(self, req: LLMRequest, *, include_reasoning: bool = True) -> Dict[str, Any]:
        effort = (req.reasoning_effort or "medium").lower()
        if effort == "xhigh":
            effort = "high"
        payload: Dict[str, Any] = {
            "model": req.model_id,
            "instructions": req.system_prompt,
            "input": req.user_prompt,
            "max_output_tokens": max(64, int(req.max_output_tokens)),
        }
        if include_reasoning and effort not in ("off", "none", "minimal"):
            payload["reasoning"] = {"effort": effort}
        return payload

    def generate(self, req: LLMRequest) -> LLMResponse:
        key = self._key().strip()
        if not key:
            raise ProviderError(self.name, "OPENAI_API_KEY is not set", code="missing_key")

        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        t0 = time.monotonic()
        url = f"{self.base_url}/responses"
        payload = self._build_responses_payload(req, include_reasoning=True)
        resp = self._post(url, headers, payload, req.timeout_s)

        if resp.status_code == 400 and "reasoning" in resp.text.lower():
            payload = self._build_responses_payload(req, include_reasoning=False)
            resp = self._post(url, headers, payload, req.timeout_s)

        latency_ms = int((time.monotonic() - t0) * 1000)
        if resp.status_code >= 400:
            raise ProviderError(
                self.name,
                f"HTTP {resp.status_code}: {resp.text[:400]}",
                code=f"http_{resp.status_code}",
                retryable=resp.status_code in (429, 500, 502, 503),
            )

        data = resp.json()
        text = data.get("output_text") or ""
        if not text:
            parts = []
            for item in data.get("output", []):
                if item.get("type") == "message":
                    for content in item.get("content", []):
                        if content.get("type") in ("output_text", "text"):
                            parts.append(content.get("text", ""))
            text = "\n".join(parts).strip()

        raw_usage = data.get("usage", {})
        input_tokens = int(raw_usage.get("input_tokens", 0))
        output_tokens = int(raw_usage.get("output_tokens", 0))
        input_details = raw_usage.get("input_tokens_details") or {}
        output_details = raw_usage.get("output_tokens_details") or {}
        cache_read = int(input_details.get("cached_tokens", 0))
        reasoning_tokens = int(output_details.get("reasoning_tokens", 0))
        uncached_input = max(0, input_tokens - cache_read)

        cost = self.catalog.compute_cost_usd(
            req.model_id,
            input_tokens=uncached_input,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            reasoning_included_in_output=True,
            cache_read_tokens=cache_read,
            provider_hint=self.name,
        )
        return LLMResponse(
            text=text.strip(),
            provider=self.name,
            model_id=data.get("model", req.model_id),
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                reasoning_included_in_output=True,
                cache_read_tokens=cache_read,
                cost_usd=cost,
            ),
            latency_ms=latency_ms,
            raw_stop_reason=str(data.get("status", "completed")),
        )

    def _post(self, url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout_s: float) -> requests.Response:
        try:
            return requests.post(url, headers=headers, json=payload, timeout=timeout_s)
        except requests.RequestException as exc:
            raise ProviderError(self.name, f"Network error: {exc}", code="network", retryable=True) from exc
