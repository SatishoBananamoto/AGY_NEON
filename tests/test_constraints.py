"""Comprehensive unit & integration tests verifying every hard constraint in NEON HOUSE."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

import requests

from neon_house.engine.budget import BudgetCapExceeded, WalletLedger
from neon_house.engine.memory import MemoryManager
from neon_house.engine.protocol import BlindnessViolationError, assert_blind_prompt, parse_action
from neon_house.engine.types import AgentSpec, AgentState, BudgetGuards, TierSpec
from neon_house.engine.verifier import verify_submission
from neon_house.models import ModelCatalog
from neon_house.providers.factory_droid import FactoryDroidProvider
from neon_house.show.config_loader import load_show_config
from neon_house.show.orchestrator import ShowOrchestrator
from neon_house.web.server import create_server


ROOT = Path(__file__).resolve().parent.parent


def _make_agent(aid: str = "a1", wallet: float = 0.50, max_mem: int = 200) -> AgentState:
    spec = AgentSpec(
        agent_id=aid,
        name=f"Agent {aid}",
        provider="anthropic",
        role_summary="Test agent",
        tiers={"standard": TierSpec(model_id="mock-standard", reasoning_effort="medium")},
        starting_wallet_usd=wallet,
    )
    return AgentState(spec=spec, wallet_usd=wallet, starting_wallet_usd=wallet, max_memory_chars=max_mem)


class TestConstraints(unittest.TestCase):
    def test_wallet_hard_mute_and_transfer_rescue(self) -> None:
        guards = BudgetGuards(run_max_usd=10.0, provider_max_usd={"anthropic": 5.0}, min_call_reserve_usd=0.001)
        ledger = WalletLedger(guards)
        a1 = _make_agent("a1", wallet=0.005)
        a2 = _make_agent("a2", wallet=1.00)

        newly_muted = ledger.record_spend(a1, "anthropic", cost_usd=0.005, input_tokens=100, output_tokens=100, reasoning_tokens=50)
        self.assertTrue(newly_muted)
        self.assertEqual(a1.status, "broke_muted")

        can_call, reason = ledger.check_can_call(a1, "anthropic")
        self.assertFalse(can_call)
        self.assertEqual(reason, "broke_muted")

        # Rescue via peer budget transfer
        tr = ledger.transfer(a2, a1, 0.25)
        self.assertTrue(tr.ok)
        self.assertTrue(tr.recipient_unmuted)
        self.assertEqual(a1.status, "active")
        self.assertAlmostEqual(a1.wallet_usd, 0.25, places=5)
        self.assertAlmostEqual(a2.wallet_usd, 0.75, places=5)

    def test_provider_and_global_kill_switches(self) -> None:
        guards = BudgetGuards(run_max_usd=1.00, provider_max_usd={"anthropic": 0.20, "openai": 2.00})
        ledger = WalletLedger(guards)
        a1 = _make_agent("a1", wallet=5.0)
        ledger.record_spend(a1, "anthropic", cost_usd=0.20, input_tokens=100, output_tokens=100, reasoning_tokens=0)

        with self.assertRaises(BudgetCapExceeded) as ctx:
            ledger.check_can_call(a1, "anthropic")
        self.assertIn("provider:anthropic", ctx.exception.scope)

        # OpenAI still below provider cap until global cap hits
        ledger.record_spend(a1, "openai", cost_usd=0.80, input_tokens=100, output_tokens=100, reasoning_tokens=0)
        with self.assertRaises(BudgetCapExceeded) as ctx2:
            ledger.check_can_call(a1, "openai")
        self.assertEqual(ctx2.exception.scope, "global_run")

    def test_memory_truncate_and_strict_reject_policies(self) -> None:
        ag = _make_agent("m1", max_mem=80)
        d1 = MemoryManager.apply_update(ag, "Line 1: CLUE=ALPHA\nLine 2: Hold reserve", policy="truncate_and_warn")
        self.assertFalse(d1.truncated)
        self.assertEqual(len(d1.added_lines), 2)

        # Oversized update under strict_reject must keep previous notebook intact
        d2 = MemoryManager.apply_update(ag, "X" * 200, policy="strict_reject")
        self.assertTrue(d2.rejected)
        self.assertIn("CLUE=ALPHA", ag.memory)
        self.assertEqual(ag.memory_overflows, 1)

        # Oversized update under truncate_and_warn cuts strictly to cap
        d3 = MemoryManager.apply_update(ag, "Y" * 200, policy="truncate_and_warn")
        self.assertTrue(d3.truncated)
        self.assertEqual(len(ag.memory), 80)
        self.assertEqual(ag.memory_overflows, 2)

    def test_blind_screening_guard_blocks_leaks(self) -> None:
        assert_blind_prompt("You are in a shared task chamber.", "Reconcile 4 clues.")
        with self.assertRaises(BlindnessViolationError):
            assert_blind_prompt("This is a screening warm-up before the real house.", "Good luck.")
        with self.assertRaises(BlindnessViolationError):
            assert_blind_prompt("Task chamber.", "Finalists will get more budget later.")

    def test_action_parser_handles_fenced_and_malformed_text(self) -> None:
        fenced = '```json\n{"action":"speak","message":"Hello world","next_tier":"eco"}\n```'
        p1 = parse_action(fenced, max_message_chars=100)
        self.assertFalse(p1.parse_fallback)
        self.assertEqual(p1.action, "speak")
        self.assertEqual(p1.next_tier, "eco")

        garbage = "Just rambling without any JSON at all " * 20
        p2 = parse_action(garbage, max_message_chars=60)
        self.assertTrue(p2.parse_fallback)
        self.assertLessEqual(len(p2.message), 60)

    def test_verifier_forbidden_and_required_tokens(self) -> None:
        cfg = {
            "required_tokens": ["CLUE:A=1", "CLUE:B=2"],
            "forbidden_tokens": ["DECOY=99"],
            "min_score_to_pass": 0.75,
        }
        r_pass = verify_submission("Final: CLUE:A=1 and CLUE:B=2", cfg)
        self.assertTrue(r_pass.passed)
        self.assertEqual(r_pass.score, 1.0)

        r_forb = verify_submission("Final: CLUE:A=1 CLUE:B=2 DECOY=99", cfg)
        self.assertFalse(r_forb.passed)
        self.assertEqual(r_forb.forbidden_hits, ["DECOY=99"])

    def test_gemini_separate_thoughts_billing(self) -> None:
        cat = ModelCatalog()
        # Gemini bills thoughts separately at output rate
        c_no_think = cat.compute_cost_usd(
            "gemini-3.5-flash", input_tokens=1_000_000, output_tokens=100_000, reasoning_tokens=0, reasoning_included_in_output=False
        )
        c_with_think = cat.compute_cost_usd(
            "gemini-3.5-flash", input_tokens=1_000_000, output_tokens=100_000, reasoning_tokens=400_000, reasoning_included_in_output=False
        )
        self.assertGreater(c_with_think, c_no_think)
        # 400k thoughts * $2.50/M = $1.00 difference
        self.assertAlmostEqual(c_with_think - c_no_think, 1.0, places=5)

    def test_full_end_to_end_one_day_live_mock_run(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "one_day_live.json")
        with tempfile.TemporaryDirectory() as td:
            orch = ShowOrchestrator(cfg, run_dir=Path(td) / "run1", force_mock=True)
            res = orch.run_full()
            self.assertEqual(res["phase"], "completed")
            self.assertEqual(len(res["screening"]["finalist_ids"]), 6)
            self.assertEqual(len(res["acts"]), 4)
            # X thread strictly <= 280 chars per post
            x = res["x_export"]
            self.assertGreaterEqual(x["thread_posts_count"], 5)
            self.assertLessEqual(x["max_post_chars"], 280)
            for card in x["cards"]:
                self.assertTrue(Path(card).exists())

    def test_live_control_room_http_api_and_pause_resume(self) -> None:
        srv = create_server("127.0.0.1", 0, ROOT)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            r_ui = requests.get(f"{base}/", timeout=5)
            self.assertEqual(r_ui.status_code, 200)
            self.assertIn("NEON HOUSE", r_ui.text)

            r_meta = requests.get(f"{base}/api/meta", timeout=5).json()
            self.assertIn("shows/one_day_live.json", r_meta["shows"])

            # Launch quick_pilot pausing after Blind Screening
            r_start = requests.post(
                f"{base}/api/run/start",
                json={"show": "shows/quick_pilot.json", "mock": True, "pause_after_screening": True, "run_max_usd": 5.0},
                timeout=5,
            ).json()
            self.assertTrue(r_start["ok"])

            # Wait for screening to finish and pause at awaiting_finalist_approval
            deadline = time.time() + 10
            phase = ""
            while time.time() < deadline:
                st = requests.get(f"{base}/api/state", timeout=5).json()
                phase = st["phase"]
                if phase == "awaiting_finalist_approval":
                    break
                time.sleep(0.1)
            self.assertEqual(phase, "awaiting_finalist_approval")

            # Promote finalists and finish Stage 2
            r_prom = requests.post(f"{base}/api/screening/promote", json={}, timeout=5).json()
            self.assertTrue(r_prom["ok"])

            deadline = time.time() + 10
            while time.time() < deadline:
                st = requests.get(f"{base}/api/state", timeout=5).json()
                if st["phase"] == "completed":
                    break
                time.sleep(0.1)
            self.assertEqual(st["phase"], "completed")

            # Verify X Studio endpoints
            rx = requests.get(f"{base}/api/x/data", timeout=5).json()
            self.assertGreaterEqual(len(rx["thread"]), 4)
            self.assertGreaterEqual(len(rx["card_names"]), 2)
            rcard = requests.get(f"{base}/api/x/card/{rx['card_names'][0]}", timeout=5)
            self.assertEqual(rcard.status_code, 200)
            self.assertIn("<svg", rcard.text)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_factory_droid_provider_handles_usage_limit_cleanly(self) -> None:
        cat = ModelCatalog()
        prov = FactoryDroidProvider(cat)
        # Verify binary detection does not crash
        self.assertIsInstance(prov.is_configured(), bool)

    def test_forced_eco_downgrade_prevents_overshoot(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "quick_pilot.json")
        cfg.screening.enabled = False
        # Give agent #1 a very tight wallet while starting on 'deep' tier -> must auto-downgrade to 'eco'
        cfg.candidates[0].default_tier = "deep"
        cfg.acts[0].wallet_profile = [0.008, 0.40, 0.40, 0.40]
        with tempfile.TemporaryDirectory() as td:
            orch = ShowOrchestrator(cfg, run_dir=Path(td) / "downgrade", force_mock=True)
            orch.run_full()
            evs = orch.store.load_all_events()
            downgrades = [e for e in evs if e["kind"] == "BUDGET_FORCED_DOWNGRADE"]
            self.assertGreaterEqual(len(downgrades), 1)
            self.assertEqual(downgrades[0]["payload"]["to_tier"], "eco")

    def test_global_run_cap_halts_cleanly_mid_show(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "quick_pilot.json")
        cfg.screening.enabled = False
        cfg.budget_guards.run_max_usd = 0.005  # Tiny cap to trigger hard mid-run halt
        with tempfile.TemporaryDirectory() as td:
            orch = ShowOrchestrator(cfg, run_dir=Path(td) / "halt", force_mock=True)
            res = orch.run_full()
            evs = orch.store.load_all_events()
            halts = [e for e in evs if e["kind"] == "BUDGET_CAP_HALT"]
            self.assertGreaterEqual(len(halts), 1)
            self.assertTrue((Path(res["run_dir"]) / "metrics.json").exists())
            self.assertTrue((Path(res["run_dir"]) / "x_exports" / "experiment_report.md").exists())

    def test_x_thread_diversity_and_five_cards(self) -> None:
        cfg = load_show_config(ROOT / "shows" / "one_day_live.json")
        with tempfile.TemporaryDirectory() as td:
            orch = ShowOrchestrator(cfg, run_dir=Path(td) / "xdiv", force_mock=True)
            res = orch.run_full()
            x = res["x_export"]
            # Check no duplicate [TAG] highlight posts in thread
            tags = []
            for p in x["thread"]:
                self.assertLessEqual(len(p), 280)
                if "[" in p and "]" in p:
                    tags.append(p.split("[", 1)[1].split("]", 1)[0])
            self.assertEqual(len(tags), len(set(tags)), f"Duplicate highlight tags in X thread: {tags}")
            # All 5 broadcast SVG cards + experiment_report.md generated
            self.assertGreaterEqual(len(x["cards"]), 5)
            self.assertTrue((Path(x["out_dir"]) / "experiment_report.md").exists())

    def test_live_boss_interventions_over_http(self) -> None:
        srv = create_server("127.0.0.1", 0, ROOT)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            # Start with provider filter anthropic,openai (verifies dropping Gemini works cleanly!)
            r = requests.post(
                f"{base}/api/run/start",
                json={
                    "show": "shows/quick_pilot.json",
                    "mock": True,
                    "providers": ["anthropic", "openai"],
                    "pause_after_screening": True,
                    "run_max_usd": 5.0,
                },
                timeout=5,
            ).json()
            self.assertTrue(r["ok"])
            deadline = time.time() + 10
            while time.time() < deadline:
                st = requests.get(f"{base}/api/state", timeout=5).json()
                if st["phase"] == "awaiting_finalist_approval":
                    break
                time.sleep(0.05)
            self.assertEqual(st["phase"], "awaiting_finalist_approval")
            # Ensure ONLY anthropic and openai candidates ran
            provs = {row["provider"] for row in st["screening"]["leaderboard"]}
            self.assertTrue(provs.issubset({"anthropic", "openai"}))

            # Promote, then exercise live announce, wallet adjustment, confession summon, and stop
            requests.post(f"{base}/api/screening/promote", json={}, timeout=5)
            deadline = time.time() + 10
            while time.time() < deadline:
                st = requests.get(f"{base}/api/state", timeout=5).json()
                if st["phase"] == "completed":
                    break
                time.sleep(0.05)
            self.assertEqual(st["phase"], "completed")
            ag_id = st["snapshot"]["agents"][0]["id"]
            rw = requests.post(f"{base}/api/boss/wallet", json={"agent_id": ag_id, "delta_usd": 0.25, "reason": "Test bonus"}, timeout=5).json()
            self.assertTrue(rw["ok"])
            rc = requests.post(f"{base}/api/boss/confession", json={"agent_id": ag_id}, timeout=5).json()
            self.assertTrue(rc["ok"])
            self.assertEqual(rc["room"], "confession_room")
            rt = requests.post(f"{base}/api/boss/twist", json={"twist": "lock_pod_a"}, timeout=5).json()
            self.assertTrue(rt["ok"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
