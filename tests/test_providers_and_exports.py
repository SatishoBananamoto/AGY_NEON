"""Wire-format & fallback tests for Anthropic, OpenAI, Gemini, Factory CLI, SVG XML, and offline X export."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock, patch

from neon_house.__main__ import main as cli_main
from neon_house.models import ModelCatalog
from neon_house.providers.anthropic_api import AnthropicProvider
from neon_house.providers.base import LLMRequest, ProviderError
from neon_house.providers.factory_droid import FactoryDroidProvider
from neon_house.providers.gemini_api import GeminiProvider
from neon_house.providers.openai_api import OpenAIProvider
from neon_house.show.config_loader import load_show_config
from neon_house.show.orchestrator import ShowOrchestrator


ROOT = Path(__file__).resolve().parent.parent


def _fake_http(status: int, body: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.text = json.dumps(body)
    resp.json.return_value = body
    return resp


class TestProvidersAndExports(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = ModelCatalog()

    def test_anthropic_wire_effort_and_400_fallback(self) -> None:
        prov = AnthropicProvider(self.catalog, api_key="sk-ant-test")
        req = LLMRequest(
            system_prompt="sys",
            user_prompt="usr",
            model_id="claude-sonnet-5-5",
            reasoning_effort="high",
            max_output_tokens=300,
        )
        ok_body = {
            "model": "claude-sonnet-5-5",
            "content": [{"type": "thinking", "thinking": "checking"}, {"type": "text", "text": '{"action":"speak","message":"hi"}'}],
            "usage": {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 200},
            "stop_reason": "end_turn",
        }
        with patch("neon_house.providers.anthropic_api.requests.post") as mock_post:
            mock_post.side_effect = [
                _fake_http(400, {"error": {"message": "output_config effort not supported"}}),
                _fake_http(200, ok_body),
            ]
            res = prov.generate(req)
            self.assertEqual(mock_post.call_count, 2)
            # First call included output_config.effort
            self.assertEqual(mock_post.call_args_list[0].kwargs["json"]["output_config"]["effort"], "high")
            # Second fallback call omitted output_config
            self.assertNotIn("output_config", mock_post.call_args_list[1].kwargs["json"])
            self.assertIn('"action":"speak"', res.text)
            self.assertGreater(res.usage.cost_usd, 0.0)

    def test_openai_responses_wire_and_reasoning_tokens(self) -> None:
        prov = OpenAIProvider(self.catalog, api_key="sk-openai-test")
        req = LLMRequest(
            system_prompt="sys",
            user_prompt="usr",
            model_id="o3",
            reasoning_effort="high",
            max_output_tokens=400,
        )
        ok_body = {
            "model": "o3",
            "status": "completed",
            "output_text": '{"action":"speak","message":"verified"}',
            "usage": {
                "input_tokens": 2000,
                "output_tokens": 1000,
                "input_tokens_details": {"cached_tokens": 500},
                "output_tokens_details": {"reasoning_tokens": 700},
            },
        }
        with patch("neon_house.providers.openai_api.requests.post", return_value=_fake_http(200, ok_body)) as mp:
            res = prov.generate(req)
            sent = mp.call_args.kwargs["json"]
            self.assertEqual(sent["reasoning"]["effort"], "high")
            self.assertEqual(res.usage.reasoning_tokens, 700)
            self.assertEqual(res.usage.cache_read_tokens, 500)
            self.assertGreater(res.usage.cost_usd, 0.0)

    def test_gemini_thinking_level_and_legacy_budget(self) -> None:
        prov = GeminiProvider(self.catalog, api_key="AIza-test")
        body = {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"action":"speak","message":"ok"}'}]}}],
            "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200, "thoughtsTokenCount": 600},
        }
        with patch("neon_house.providers.gemini_api.requests.post", return_value=_fake_http(200, body)) as mp:
            res3 = prov.generate(LLMRequest("s", "u", "gemini-3.8-flash", reasoning_effort="high"))
            tc3 = mp.call_args.kwargs["json"]["generationConfig"]["thinkingConfig"]
            self.assertEqual(tc3, {"thinkingLevel": "high"})
            self.assertEqual(res3.usage.reasoning_tokens, 600)
            self.assertFalse(res3.usage.reasoning_included_in_output)

            prov.generate(LLMRequest("s", "u", "gemini-2.5-flash", reasoning_effort="medium"))
            tc25 = mp.call_args.kwargs["json"]["generationConfig"]["thinkingConfig"]
            self.assertEqual(tc25, {"thinkingBudget": 2048})

    def test_factory_droid_success_and_usage_limit_parsing(self) -> None:
        prov = FactoryDroidProvider(self.catalog, binary="/usr/bin/true")
        ok_proc = MagicMock(
            returncode=0,
            stdout=json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "result": '{"action":"speak","message":"droid ok"}',
                    "usage": {"input_tokens": 400, "output_tokens": 120, "thinking_tokens": 40},
                }
            ),
            stderr="",
        )
        with patch("neon_house.providers.factory_droid.subprocess.run", return_value=ok_proc):
            res = prov.generate(LLMRequest("s", "u", "claude-haiku-4-5-20251001", reasoning_effort="low"))
            self.assertIn("droid ok", res.text)
            self.assertEqual(res.usage.reasoning_tokens, 40)

        err_proc = MagicMock(
            returncode=0,
            stdout=json.dumps(
                {
                    "type": "result",
                    "subtype": "failure",
                    "is_error": True,
                    "error_code": "usage_limit",
                    "result": "402 spend limit reached",
                }
            ),
            stderr="",
        )
        with patch("neon_house.providers.factory_droid.subprocess.run", return_value=err_proc):
            with self.assertRaises(ProviderError) as ctx:
                prov.generate(LLMRequest("s", "u", "claude-haiku-4-5-20251001", reasoning_effort="off"))
            self.assertEqual(ctx.exception.code, "usage_limit")

    def test_svg_xml_validity_and_offline_export_x_preserves_screening(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "one_day_live.json")
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "reexport_run"
            orch = ShowOrchestrator(cfg, run_dir=run_dir, force_mock=True)
            orch.run_full()

            # Remove x_exports completely, then regenerate purely via CLI `export-x`
            xdir = run_dir / "x_exports"
            for p in (xdir / "cards").glob("*.svg"):
                p.unlink()
            rc = cli_main(["export-x", "--run", str(run_dir), "--title", "Re-Export Check"])
            self.assertEqual(rc, 0)

            svgs = sorted((xdir / "cards").glob("*.svg"))
            names = [p.name for p in svgs]
            self.assertIn("04_screening_bracket.svg", names)
            self.assertIn("05_memory_spotlight.svg", names)
            for svg_path in svgs:
                tree = ET.fromstring(svg_path.read_text(encoding="utf-8"))
                self.assertTrue(tree.tag.endswith("svg"), f"Invalid SVG root in {svg_path.name}")


if __name__ == "__main__":
    unittest.main()
