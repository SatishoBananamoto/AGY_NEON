"""Factory CLI (`droid exec`) provider with isolated sandbox cwd and exact JSON parsing."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from typing import Optional

from ..models import ModelCatalog
from .base import BaseProvider, LLMRequest, LLMResponse, ProviderError, TokenUsage


class FactoryDroidProvider(BaseProvider):
    name = "factory_droid"

    def __init__(self, catalog: ModelCatalog, binary: Optional[str] = None) -> None:
        self.catalog = catalog
        self.binary = binary or shutil.which("droid") or ""

    def is_configured(self) -> bool:
        return bool(self.binary)

    def generate(self, req: LLMRequest) -> LLMResponse:
        if not self.binary:
            raise ProviderError(self.name, "`droid` binary not found in PATH", code="missing_binary")

        combined_prompt = (
            f"SYSTEM INSTRUCTIONS:\n{req.system_prompt}\n\n"
            f"USER INPUT:\n{req.user_prompt}\n\n"
            "Do not call any tools. Respond with ONLY the requested JSON object."
        )
        cmd = [
            self.binary,
            "exec",
            "-o",
            "json",
            "-m",
            req.model_id,
            "--disable-builtin-skills",
            "--only-tools",
            "TodoWrite",
        ]
        if req.reasoning_effort:
            cmd.extend(["-r", req.reasoning_effort])

        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="neon_droid_") as tmp_cwd:
            cmd.extend(["--cwd", tmp_cwd, combined_prompt])
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=req.timeout_s,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise ProviderError(self.name, f"droid exec timed out after {req.timeout_s}s", code="timeout", retryable=True) from exc
            except OSError as exc:
                raise ProviderError(self.name, f"Failed to run droid: {exc}", code="os_error") from exc

        latency_ms = int((time.monotonic() - t0) * 1000)
        raw_out = (proc.stdout or "").strip()
        if not raw_out:
            raise ProviderError(self.name, f"Empty stdout (rc={proc.returncode}): {(proc.stderr or '')[:300]}", code="empty_output")

        try:
            data = json.loads(raw_out.splitlines()[-1])
        except json.JSONDecodeError as exc:
            raise ProviderError(self.name, f"Non-JSON output: {raw_out[:300]}", code="parse_error") from exc

        if data.get("is_error") or data.get("subtype") == "failure":
            code = str(data.get("error_code") or "droid_error")
            msg = str(data.get("result") or "Unknown Factory CLI error")[:400]
            raise ProviderError(self.name, msg, code=code, retryable=code in ("rate_limit", "timeout"))

        usage = data.get("usage") or {}
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        thinking_tokens = int(usage.get("thinking_tokens", 0))
        cache_read = int(usage.get("cache_read_input_tokens", 0))
        cache_write = int(usage.get("cache_creation_input_tokens", 0))

        cost = self.catalog.compute_cost_usd(
            req.model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=thinking_tokens,
            reasoning_included_in_output=True,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            provider_hint=self.name,
        )
        return LLMResponse(
            text=str(data.get("result") or "").strip(),
            provider=self.name,
            model_id=req.model_id,
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=thinking_tokens,
                reasoning_included_in_output=True,
                cache_read_tokens=cache_read,
                cache_write_tokens=cache_write,
                cost_usd=cost,
            ),
            latency_ms=latency_ms,
            raw_stop_reason=str(data.get("subtype", "success")),
        )
