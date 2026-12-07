"""Model pricing catalog and exact micro-dollar cost calculation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent.parent / "config" / "models.json"


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    provider: str
    display_name: str
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float
    cache_write_per_mtok: float
    reasoning_mode: str
    supported_efforts: List[str]
    default_effort: str
    is_fallback: bool = False


class ModelCatalog:
    """Loads pricing & reasoning specs from config/models.json."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or DEFAULT_CATALOG_PATH
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self._fallback = raw.get(
            "fallback_pricing_per_mtok",
            {"input": 5.0, "output": 25.0, "cache_read": 0.5, "cache_write": 6.25},
        )
        self._models: Dict[str, ModelSpec] = {}
        for mid, data in raw.get("models", {}).items():
            self._models[mid] = ModelSpec(
                model_id=mid,
                provider=data["provider"],
                display_name=data.get("display_name", mid),
                input_per_mtok=float(data["input_per_mtok"]),
                output_per_mtok=float(data["output_per_mtok"]),
                cache_read_per_mtok=float(data.get("cache_read_per_mtok", 0.0)),
                cache_write_per_mtok=float(data.get("cache_write_per_mtok", 0.0)),
                reasoning_mode=data.get("reasoning_mode", "none"),
                supported_efforts=list(data.get("supported_efforts", ["low", "medium", "high"])),
                default_effort=data.get("default_effort", "medium"),
            )

    def get(self, model_id: str, provider_hint: str = "unknown") -> ModelSpec:
        if model_id in self._models:
            return self._models[model_id]
        # Safe conservative fallback so unknown model IDs never under-bill spend.
        return ModelSpec(
            model_id=model_id,
            provider=provider_hint,
            display_name=f"{model_id} (fallback rate)",
            input_per_mtok=float(self._fallback["input"]),
            output_per_mtok=float(self._fallback["output"]),
            cache_read_per_mtok=float(self._fallback.get("cache_read", 0.5)),
            cache_write_per_mtok=float(self._fallback.get("cache_write", 6.25)),
            reasoning_mode="none",
            supported_efforts=["off", "low", "medium", "high"],
            default_effort="medium",
            is_fallback=True,
        )

    def list_models(self) -> List[ModelSpec]:
        return list(self._models.values())

    def compute_cost_usd(
        self,
        model_id: str,
        *,
        input_tokens: int,
        output_tokens: int,
        reasoning_tokens: int = 0,
        reasoning_included_in_output: bool = True,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        provider_hint: str = "unknown",
    ) -> float:
        """Compute exact USD cost.

        Note: Anthropic Messages API & OpenAI Responses API include reasoning/thinking
        tokens inside `output_tokens`. Google Gemini reports `thoughtsTokenCount`
        separately from `candidatesTokenCount` (`reasoning_included_in_output=False`).
        """
        spec = self.get(model_id, provider_hint=provider_hint)
        billable_output = max(0, int(output_tokens))
        if not reasoning_included_in_output:
            billable_output += max(0, int(reasoning_tokens))

        billable_input = max(0, int(input_tokens))
        c_read = max(0, int(cache_read_tokens))
        c_write = max(0, int(cache_write_tokens))

        cost = (
            (billable_input / 1_000_000.0) * spec.input_per_mtok
            + (billable_output / 1_000_000.0) * spec.output_per_mtok
            + (c_read / 1_000_000.0) * spec.cache_read_per_mtok
            + (c_write / 1_000_000.0) * spec.cache_write_per_mtok
        )
        return round(cost, 8)
