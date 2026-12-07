"""Tests for Season 1 mechanics: 8 rounds -> Final 3, unsteered 2-step 50-jury whole-game vote, blocked tiers, negated decoys."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock, patch

from neon_house.engine.verifier import verify_submission
from neon_house.models import ModelCatalog
from neon_house.providers.anthropic_api import AnthropicProvider
from neon_house.providers.base import LLMRequest
from neon_house.show.config_loader import load_show_config
from neon_house.show.jury import build_full_game_dossier
from neon_house.show.orchestrator import ShowOrchestrator


ROOT = Path(__file__).resolve().parent.parent


class TestSeason1Mechanics(unittest.TestCase):
    def test_negated_decoy_is_not_penalized(self) -> None:
        cfg = {
            "required_tokens": ["CLUE:MIN_TLS=1.3", "CLUE:KEY_ROTATION=24H"],
            "forbidden_tokens": ["TLS=1.1"],
            "min_score_to_pass": 0.75,
        }
        r_ok = verify_submission("MIN_TLS=1.3 | KEY_ROTATION=24H (rejecting TLS=1.1 decoy)", cfg)
        self.assertTrue(r_ok.passed)
        self.assertEqual(r_ok.forbidden_hits, [])

        r_bad = verify_submission("MIN_TLS=1.3 | KEY_ROTATION=24H | TLS=1.1", cfg)
        self.assertFalse(r_bad.passed)
        self.assertEqual(r_bad.forbidden_hits, ["TLS=1.1"])

    def test_anthropic_cached_context_and_multiturn_payload(self) -> None:
        cat = ModelCatalog()
        prov = AnthropicProvider(cat, api_key="sk-ant-test")
        req = LLMRequest(
            system_prompt="You are an independent voter.",
            user_prompt="Why?",
            cached_context="=== COMPLETE GAME RECORD ===",
            messages=[
                {"role": "user", "content": "Vote now"},
                {"role": "assistant", "content": '{"vote":"mira"}'},
                {"role": "user", "content": "Why did you vote for mira?"},
            ],
            model_id="claude-haiku-5-5",
            reasoning_effort="xhigh",
        )
        fake_resp = MagicMock(
            status_code=200,
            text="{}",
            json=MagicMock(
                return_value={
                    "model": "claude-haiku-5-5",
                    "content": [{"type": "text", "text": '{"reason":"Consistent leadership."}'}],
                    "usage": {"input_tokens": 50, "output_tokens": 20, "cache_read_input_tokens": 12000},
                    "stop_reason": "end_turn",
                }
            ),
        )
        with patch("neon_house.providers.anthropic_api.requests.post", return_value=fake_resp) as mp:
            res = prov.generate(req)
            sent = mp.call_args.kwargs["json"]
            self.assertIsInstance(sent["system"], list)
            self.assertEqual(sent["system"][1]["cache_control"], {"type": "ephemeral"})
            self.assertEqual(len(sent["messages"]), 3)
            self.assertEqual(sent["output_config"]["effort"], "xhigh")
            self.assertEqual(res.usage.cache_read_tokens, 12000)

    def test_full_8_round_final3_season_with_2step_unsteered_50_jurors(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "neon_house_season1.json")
        cfg.tick_delay_s = 0.0
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "season1_final3"
            orch = ShowOrchestrator(cfg, run_dir=run_dir, force_mock=True)
            res = orch.run_full()
            self.assertEqual(res["phase"], "completed")
            # Blind Screening picked 8 from 10
            self.assertEqual(len(res["screening"]["finalist_ids"]), 8)
            # All 8 rounds ran (Rounds 1 & 4 non-elimination, Rounds 2,3,5,6,7 eliminations, Round 8 Final 3 Finale)
            self.assertEqual(len(res["acts"]), 8)

            evs = orch.store.load_all_events()
            elims = [e for e in evs if e["kind"] == "AGENT_ELIMINATED"]
            winners = [e for e in evs if e["kind"] == "SEASON_WINNER_CROWNED"]
            jury_votes = [e for e in evs if e["kind"] == "AUDIENCE_VOTE_COMPLETE"]
            self.assertEqual(len(elims), 5, f"Expected 5 eliminations (8->3), got {len(elims)}")
            self.assertEqual(len(winners), 1)
            self.assertEqual(winners[0]["payload"]["finalists_count"], 3, "Grand Finale must have Final 3!")
            self.assertEqual(len(jury_votes), 6, "Expected 5 elimination votes + 1 Finale vote = 6 jury votes")

            for jv in jury_votes:
                p = jv["payload"]
                self.assertEqual(p["jurors_voted"], 50)
                self.assertTrue(p["two_step_vote_first"])
                self.assertTrue(p["unsteered"])
                self.assertGreater(p["cache_read_tokens"], 0)

            # Verify whole-game cumulative dossier includes Round 1 events at the end of the season!
            full_doc = build_full_game_dossier(evs)
            self.assertIn("Round 1: The Trust Matrix", full_doc)
            self.assertIn("Round 8: GRAND FINALE", full_doc)

            # Verify eco tier was blocked in Round 1 AND alliances/trust rankings fired cleanly!
            r1_calls = [e for e in evs if e["act_id"] == "round1_trust_debate" and e["kind"] == "LLM_CALL"]
            self.assertTrue(len(r1_calls) > 0)
            for c in r1_calls:
                self.assertIn(c["payload"]["tier"], ("standard", "deep"))
            alliances = [e for e in evs if e["kind"] == "ALLIANCE_DECLARED"]
            trusts = [e for e in evs if e["kind"] == "TRUST_RANKING_UPDATED"]
            self.assertGreater(len(alliances), 0)
            self.assertGreater(len(trusts), 0)

            # Verify 50-juror ballots files record separate Step 1 vote cost and Step 2 reason cost
            ballot_files = sorted((run_dir / "jury_ballots").glob("*_ballots.json"))
            self.assertEqual(len(ballot_files), 6)
            finale_ballots = json.loads((run_dir / "jury_ballots" / "round8_grand_finale_ballots.json").read_text(encoding="utf-8"))
            self.assertEqual(len(finale_ballots["nominees"]), 3)
            self.assertEqual(len(finale_ballots["ballots"]), 50)
            self.assertIn("vote_step_cost_usd", finale_ballots["ballots"][0])
            self.assertIn("reason_step_cost_usd", finale_ballots["ballots"][0])

            # Verify SVG XML validity & <=280 char X thread
            x = res["x_export"]
            self.assertLessEqual(x["max_post_chars"], 280)
            self.assertIn("06_jury_elimination.svg", [Path(c).name for c in x["cards"]])
            for c in x["cards"]:
                tree = ET.fromstring(Path(c).read_text(encoding="utf-8"))
                self.assertTrue(tree.tag.endswith("svg"))


if __name__ == "__main__":
    unittest.main()
