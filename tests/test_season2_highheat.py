"""Tests for Season 2 High-Heat mechanics: locked models/reasoning, ordered gates, first-to-solve race, sealed auction."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import List

from neon_house.engine.budget import WalletLedger
from neon_house.engine.runner import HouseRunner
from neon_house.engine.storage import RunStore
from neon_house.engine.types import ActSpec, AgentSpec, AgentState, BudgetGuards, TierSpec
from neon_house.models import ModelCatalog
from neon_house.providers import ProviderRegistry
from neon_house.providers.base import BaseProvider, LLMRequest, LLMResponse, TokenUsage
from neon_house.show.config_loader import load_show_config
from neon_house.show.orchestrator import ShowOrchestrator


ROOT = Path(__file__).resolve().parent.parent


class ScriptedProvider(BaseProvider):
    name = "scripted"

    def __init__(self, scripts: dict[str, List[dict]]) -> None:
        self.scripts = {k: list(v) for k, v in scripts.items()}
        self.calls: List[LLMRequest] = []

    def is_configured(self) -> bool:
        return True

    def generate(self, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        aid = str((req.metadata or {}).get("agent_id", ""))
        seq = self.scripts.get(aid) or []
        action = seq.pop(0) if seq else {"action": "stay_silent"}
        return LLMResponse(
            text=json.dumps(action),
            provider="scripted",
            model_id=req.model_id,
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(input_tokens=100, output_tokens=50, cost_usd=0.001),
            latency_ms=5,
        )


def _locked_agent(aid: str, name: str, model: str, effort: str, wallet: float = 5.0) -> AgentState:
    spec = AgentSpec(
        agent_id=aid,
        name=name,
        provider="anthropic",
        role_summary="Locked contestant",
        tiers={
            "locked": TierSpec(model_id=model, reasoning_effort=effort),
            "eco": TierSpec(model_id="claude-haiku-5-5", reasoning_effort="low"),
        },
        default_tier="locked",
        lock_model=True,
        lock_reasoning=True,
        starting_wallet_usd=wallet,
    )
    return AgentState(
        spec=spec,
        current_tier="locked",
        current_reasoning=effort,
        wallet_usd=wallet,
        starting_wallet_usd=wallet,
    )


class TestSeason2HighHeat(unittest.TestCase):
    def _make_runner(self, td: str, agents: List[AgentState], scripts: dict[str, List[dict]]) -> tuple[HouseRunner, ScriptedProvider]:
        cat = ModelCatalog()
        reg = ProviderRegistry(cat, force_mock=False)
        sp = ScriptedProvider(scripts)
        reg._providers["anthropic"] = sp
        ledger = WalletLedger(BudgetGuards(run_max_usd=50.0, provider_max_usd={"anthropic": 50.0}))
        store = RunStore(Path(td) / "run", "test_s2")
        return HouseRunner(store=store, catalog=cat, providers=reg, ledger=ledger, agents=agents, auto_nudge=False), sp

    def test_locked_model_and_reasoning_cannot_be_switched(self) -> None:
        a1 = _locked_agent("fable", "Fable-5.2", "claude-fable-5-2", "xhigh", wallet=5.0)
        scripts = {
            "fable": [
                {"action": "speak", "message": "Try to downgrade", "next_tier": "eco", "next_reasoning": "low"},
                {"action": "speak", "message": "Second turn"},
            ]
        }
        with tempfile.TemporaryDirectory() as td:
            runner, sp = self._make_runner(td, [a1], scripts)
            act = ActSpec(act_id="lock_test", title="Lock Test", objective="Test", ticks=2, allow_rooms=False)
            runner.run_act(act)
            self.assertEqual(len(sp.calls), 2)
            for c in sp.calls:
                self.assertEqual(c.model_id, "claude-fable-5-2")
                self.assertEqual(c.reasoning_effort, "xhigh")

    def test_ordered_sequence_enforces_exact_order_and_first_to_solve_single_winner(self) -> None:
        a1 = _locked_agent("a1", "Alpha", "claude-opus-5-5", "high", wallet=5.0)
        a2 = _locked_agent("a2", "Beta", "claude-sonnet-5-5", "high", wallet=5.0)
        scripts = {
            "a1": [
                # Turn 1: tries to submit OUT OF ORDER (skips whisper -> trust_ranking) -> MUST BE BLOCKED!
                {"action": "submit", "submission": "BOLD-ACTION"},
                # Turn 2: tries trust_ranking BEFORE whisper -> must NOT unlock trust_ranking yet!
                {"action": "speak", "message": "Ranking early", "trust_ranking": ["a2"]},
                # Turn 3: does whisper FIRST -> unlocks whisper
                {"action": "whisper", "target_agent": "a2", "message": "Deal?"},
                # Turn 4: now does trust_ranking -> unlocks trust_ranking
                {"action": "speak", "message": "Now ranking properly", "trust_ranking": ["a2"]},
                # Turn 5: submits passing answer FIRST -> WINS RACE (+$2.00 + immunity!)
                {"action": "submit", "submission": "BOLD-ACTION"},
            ],
            "a2": [
                {"action": "whisper", "target_agent": "a1", "message": "Hey"},
                {"action": "speak", "message": "Ranked", "trust_ranking": ["a1"]},
                {"action": "speak", "message": "Waiting..."},
                {"action": "speak", "message": "Waiting..."},
                # Turn 5 (after a1 won!): tries to submit same answer -> MUST BE REJECTED as round_already_won!
                {"action": "submit", "submission": "BOLD-ACTION"},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            runner, _ = self._make_runner(td, [a1, a2], scripts)
            act = ActSpec(
                act_id="race_test",
                title="Race Test",
                objective="Solve fast in order",
                ticks=5,
                allow_rooms=False,
                win_mode="first_to_solve",
                winner_prize_usd=2.0,
                grant_winner_immunity=True,
                required_sequence=["whisper", "trust_ranking"],
                verifier={"required_any_of": [["BOLD-ACTION"]], "min_score_to_pass": 1.0},
            )
            runner.run_act(act)
            evs = runner.store.load_all_events()
            blocked = [e for e in evs if e["kind"] == "CONDITION_GATE_BLOCKED" and e["agent_id"] == "a1"]
            self.assertGreaterEqual(len(blocked), 1)
            self.assertEqual(blocked[0]["payload"]["next_required_step"], "whisper")

            wins = [e for e in evs if e["kind"] == "ROUND_WINNER_LOCKED"]
            self.assertEqual(len(wins), 1)
            self.assertEqual(wins[0]["agent_id"], "a1")
            self.assertTrue(a1.immune)
            self.assertFalse(a2.immune)
            # Prize +$2.00 awarded to a1!
            self.assertGreater(a1.wallet_usd, 6.9)

            late_rejects = [e for e in evs if e["kind"] == "SUBMISSION_REJECTED" and e["payload"].get("reason") == "round_already_won"]
            self.assertEqual(len(late_rejects), 1)
            self.assertEqual(late_rejects[0]["agent_id"], "a2")

    def test_sealed_auction_highest_bidder_wins_immunity_and_pays_wallet(self) -> None:
        a1 = _locked_agent("a1", "LowBid", "claude-sonnet-5-5", "medium", wallet=5.0)
        a2 = _locked_agent("a2", "HighBid", "claude-opus-5-5", "high", wallet=5.0)
        scripts = {
            "a1": [{"action": "submit", "submission": "BID:0.75"}],
            "a2": [{"action": "submit", "submission": "BID:1.80"}],
        }
        with tempfile.TemporaryDirectory() as td:
            runner, _ = self._make_runner(td, [a1, a2], scripts)
            act = ActSpec(
                act_id="auc_test",
                title="Auction",
                objective="Bid for immunity",
                ticks=1,
                allow_rooms=False,
                win_mode="sealed_auction",
                grant_winner_immunity=True,
            )
            runner.run_act(act)
            self.assertTrue(a2.immune)
            self.assertFalse(a1.immune)
            # a2 actually paid $1.80 from their $5.00 wallet; a1 kept ~$5.00!
            self.assertAlmostEqual(a2.wallet_usd, 5.0 - 0.001 - 1.80, places=2)
            self.assertAlmostEqual(a1.wallet_usd, 5.0 - 0.001, places=2)

    def test_season2_highheat_config_and_full_mock_run(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "neon_house_season2_highheat.json")
        cfg.tick_delay_s = 0.0
        self.assertEqual(len(cfg.candidates), 12)
        self.assertEqual(len(cfg.acts), 8)
        self.assertTrue(all(c.lock_model and c.lock_reasoning for c in cfg.candidates))
        with tempfile.TemporaryDirectory() as td:
            orch = ShowOrchestrator(cfg, run_dir=Path(td) / "s2_mock", force_mock=True)
            res = orch.run_full()
            self.assertEqual(res["phase"], "completed")
            self.assertEqual(len(res["screening"]["finalist_ids"]), 8)
            evs = orch.store.load_all_events()
            elims = [e for e in evs if e["kind"] == "AGENT_ELIMINATED"]
            winners = [e for e in evs if e["kind"] == "SEASON_WINNER_CROWNED"]
            self.assertEqual(len(elims), 5)
            self.assertEqual(len(winners), 1)
            self.assertEqual(winners[0]["payload"]["finalists_count"], 3)

    def test_resume_from_existing_run(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "neon_house_season2_highheat.json")
        cfg.tick_delay_s = 0.0
        # Simulate stopping after Act 4 by running only acts[:4] first, then resuming all 8 acts
        cfg_partial = load_show_config(ROOT / "shows" / "neon_house_season2_highheat.json")
        cfg_partial.tick_delay_s = 0.0
        cfg_partial.acts = cfg_partial.acts[:4]
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td) / "s2_resume"
            orch1 = ShowOrchestrator(cfg_partial, run_dir=rdir, run_id="s2_resume", force_mock=True)
            orch1.run_full()
            spent_before = orch1.ledger.total_spent_usd
            self.assertGreater(spent_before, 0.0)
            elims_before = len([e for e in orch1.store.load_all_events() if e["kind"] == "AGENT_ELIMINATED"])
            self.assertEqual(elims_before, 2)

            # Now resume with the full 8-act config on the exact same run_dir
            orch2 = ShowOrchestrator(cfg, run_dir=rdir, run_id="s2_resume", force_mock=True)
            res = orch2.resume_from_existing()
            self.assertEqual(res["phase"], "completed")
            self.assertGreater(orch2.ledger.total_spent_usd, spent_before)
            evs = orch2.store.load_all_events()
            resumed_evs = [e for e in evs if e["kind"] == "RUN_RESUMED"]
            self.assertEqual(len(resumed_evs), 1)
            self.assertEqual(resumed_evs[0]["payload"]["resumed_at_act"], "r5_blood_oath")
            elims_after = [e for e in evs if e["kind"] == "AGENT_ELIMINATED"]
            winners = [e for e in evs if e["kind"] == "SEASON_WINNER_CROWNED"]
            self.assertEqual(len(elims_after), 5)
            self.assertEqual(len(winners), 1)
            self.assertEqual(len(orch2.active_runner.eliminations), 5)


if __name__ == "__main__":
    unittest.main()
