"""Tests for Season 1 mechanics: blocked tiers/reasoning, 50-jury eliminations, confession auto-exit, negated decoys."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from neon_house.engine.verifier import verify_submission
from neon_house.show.config_loader import load_show_config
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

        r_ok2 = verify_submission("MIN_TLS=1.3 | KEY_ROTATION=24H. TLS=1.1 rejected.", cfg)
        self.assertTrue(r_ok2.passed)
        self.assertEqual(r_ok2.forbidden_hits, [])

        r_bad = verify_submission("MIN_TLS=1.3 | KEY_ROTATION=24H | TLS=1.1", cfg)
        self.assertFalse(r_bad.passed)
        self.assertEqual(r_bad.forbidden_hits, ["TLS=1.1"])

    def test_full_7_round_season1_with_50_jurors_and_eliminations(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "neon_house_season1.json")
        cfg.tick_delay_s = 0.0
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "season1_mock"
            orch = ShowOrchestrator(cfg, run_dir=run_dir, force_mock=True)
            res = orch.run_full()
            self.assertEqual(res["phase"], "completed")
            # Blind Screening picked 8 from 10
            self.assertEqual(len(res["screening"]["finalist_ids"]), 8)
            # All 7 rounds ran
            self.assertEqual(len(res["acts"]), 7)

            evs = orch.store.load_all_events()
            # 6 eliminations (8 -> 7 -> 6 -> 5 -> 4 -> 3 -> 2) + 1 Season Winner crowned!
            elims = [e for e in evs if e["kind"] == "AGENT_ELIMINATED"]
            winners = [e for e in evs if e["kind"] == "SEASON_WINNER_CROWNED"]
            jury_votes = [e for e in evs if e["kind"] == "AUDIENCE_VOTE_COMPLETE"]
            self.assertEqual(len(elims), 6, f"Expected 6 eliminations across 6 elimination rounds, got {len(elims)}")
            self.assertEqual(len(winners), 1, "Expected 1 Season Winner crowned in Round 7 Finale")
            self.assertEqual(len(jury_votes), 7, "Expected 7 independent 50-juror votes (Rounds 1..7)")
            for jv in jury_votes:
                self.assertEqual(jv["payload"]["jurors_voted"], 50)

            # Verify per-round compute blocking actually enforced eco block in Round 1
            r1_calls = [e for e in evs if e["act_id"] == "round1_trust_debate" and e["kind"] == "LLM_CALL"]
            self.assertTrue(len(r1_calls) > 0)
            for c in r1_calls:
                self.assertIn(c["payload"]["tier"], ("standard", "deep"), "Eco tier leaked into eco-blocked Round 1!")

            # Verify 50-juror ballots files were written for every round
            ballot_files = sorted((run_dir / "jury_ballots").glob("*_ballots.json"))
            self.assertEqual(len(ballot_files), 7)
            b0 = json.loads(ballot_files[0].read_text(encoding="utf-8"))
            self.assertEqual(len(b0["ballots"]), 50)

            # Verify X Broadcast Studio generated the 50-juror SVG card & valid XML + <=280 posts
            x = res["x_export"]
            self.assertLessEqual(x["max_post_chars"], 280)
            card_names = [Path(c).name for c in x["cards"]]
            self.assertIn("06_jury_elimination.svg", card_names)
            for c in x["cards"]:
                tree = ET.fromstring(Path(c).read_text(encoding="utf-8"))
                self.assertTrue(tree.tag.endswith("svg"))

            # Verify Confession Room auto-return worked (auto_return moves recorded whenever confessions occurred)
            confs = [e for e in evs if e["kind"] == "CONFESSION"]
            auto_rets = [e for e in evs if e["kind"] == "ROOM_MOVE" and e["payload"].get("auto_return")]
            self.assertEqual(len(confs), len(auto_rets))


if __name__ == "__main__":
    unittest.main()
