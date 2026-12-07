"""Direct Google Gemini API provider with thinkingLevel / thinkingBudget support."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Optional

import requests

from ..models import ModelCatalog
from .base import BaseProvider, LLMRequest, LLMResponse, ProviderError, TokenUsage


GEMINI_BUDGET_MAP = {
    "off": 0,
    "minimal": 0,
    "low": 1024,
    "medium": 2048,
    "high": 4096,
}


class GeminiProvider(BaseProvider):
    name = "gemini"

    def __init__(
        self,
        catalog: ModelCatalog,
        api_key: Optional[str] = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
    ) -> None:
        self.catalog = catalog
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")

    def _key(self) -> str:
        return self._api_key or os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")

    def is_configured(self) -> bool:
        return bool(self._key().strip())

    def _build_payload(self, req: LLMRequest, *, include_thinking: bool = True) -> Dict[str, Any]:
        spec = self.catalog.get(req.model_id, provider_hint="gemini")
        gen_cfg: Dict[str, Any] = {
            "maxOutputTokens": max(64, int(req.max_output_tokens)),
        }
        if req.temperature is not None:
            gen_cfg["temperature"] = float(req.temperature)

        effort = (req.reasoning_effort or spec.default_effort or "medium").lower()
        if include_thinking:
            if spec.reasoning_mode == "gemini_thinking_budget":
                gen_cfg["thinkingConfig"] = {"thinkingBudget": GEMINI_BUDGET_MAP.get(effort, 1024)}
            elif spec.reasoning_mode == "gemini_thinking_level":
                level = "minimal" if effort in ("off", "none") else effort
                gen_cfg["thinkingConfig"] = {"thinkingLevel": level}

        return {
            "systemInstruction": {"parts": [{"text": req.system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": req.user_prompt}]}],
            "generationConfig": gen_cfg,
        }

    def generate(self, req: LLMRequest) -> LLMResponse:
        key = self._key().strip()
        if not key:
            raise ProviderError(self.name, "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set", code="missing_key")

        url = f"{self.base_url}/models/{req.model_id}:generateContent"
        headers = {"Content-Type": "application/json", "x-goog-api-key": key}
        t0 = time.monotonic()
        payload = self._build_payload(req, include_thinking=True)
        resp = self._post(url, headers, payload, req.timeout_s)

        if resp.status_code == 400 and "thinking" in resp.text.lower():
            payload = self._build_payload(req, include_thinking=False)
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
        text_parts = []
        thinking_parts = []
        stop_reason = "stop"
        candidates = data.get("candidates") or []
        if candidates:
            cand = candidates[0]
            stop_reason = str(cand.get("finishReason", "STOP"))
            for part in (cand.get("content") or {}).get("parts", []):
                if part.get("thought"):
                    thinking_parts.append(part.get("text", ""))
                elif "text" in part:
                    text_parts.append(part.get("text", ""))

        usage = data.get("usageMetadata") or {}
        input_tokens = int(usage.get("promptTokenCount", 0))
        output_tokens = int(usage.get("candidatesTokenCount", 0))
        thoughts_tokens = int(usage.get("thoughtsTokenCount", 0))
        cache_read = int(usage.get("cachedContentTokenCount", 0))
        uncached_input = max(0, input_tokens - cache_read)

        # Gemini bills thoughtsTokenCount separately from candidatesTokenCount at the output rate.
        cost = self.catalog.compute_cost_usd(
            req.model_id,
            input_tokens=uncached_input,
            output_tokens=output_tokens,
            reasoning_tokens=thoughts_tokens,
            reasoning_included_in_output=False,
            cache_read_tokens=cache_read,
            provider_hint=self.name,
        )
        return LLMResponse(
            text="\n".join(text_parts).strip(),
            provider=self.name,
            model_id=req.model_id,
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=thoughts_tokens,
                reasoning_included_in_output=False,
                cache_read_tokens=cache_read,
                cost_usd=cost,
            ),
            latency_ms=latency_ms,
            raw_stop_reason=stop_reason,
            thinking_excerpt=("\n".join(thinking_parts))[:400],
        )

    def _post(self, url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout_s: float) -> requests.Response:
        try:
            return requests.post(url, headers=headers, json=payload, timeout=timeout_s)
        except requests.RequestException as exc:
            raise ProviderError(self.name, f"Network error: {exc}", code="network", retryable=True) from exc
