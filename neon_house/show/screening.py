"""Stage 1: Blind Screening Arena -> Composite Scoring -> Seamless Memory Carry-Over."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from ..engine.budget import WalletLedger
from ..engine.director import jaccard_similarity
from ..engine.runner import HouseRunner
from ..engine.storage import RunStore
from ..engine.types import ActSpec, AgentSpec, AgentState, ScreeningConfig
from ..models import ModelCatalog
from ..providers import ProviderRegistry


class BlindScreeningArena:
    """Runs tight-limit screening pods with zero hint of future expansion, then ranks finalists."""

    def __init__(
        self,
        *,
        store: RunStore,
        catalog: ModelCatalog,
        providers: ProviderRegistry,
        ledger: WalletLedger,
        screening_cfg: ScreeningConfig,
        candidates: List[AgentSpec],
        tick_delay_s: float = 0.0,
        on_pod_runner: Optional[Callable[[HouseRunner], None]] = None,
    ) -> None:
        self.store = store
        self.catalog = catalog
        self.providers = providers
        self.ledger = ledger
        self.cfg = screening_cfg
        self.candidates = candidates
        self.tick_delay_s = tick_delay_s
        self.on_pod_runner = on_pod_runner
        self.results: List[Dict[str, Any]] = []
        self.candidate_states: Dict[str, AgentState] = {}

    def run(self) -> Dict[str, Any]:
        """Execute all screening pods sequentially (safe for cost & rate limits) and rank candidates."""
        pod_size = max(2, self.cfg.pod_size)
        pods: List[List[AgentSpec]] = [
            self.candidates[i : i + pod_size] for i in range(0, len(self.candidates), pod_size)
        ]

        self.store.emit(
            stage="screening",
            act_id="screening_init",
            tick=0,
            kind="SCREENING_START",
            payload={
                "candidate_count": len(self.candidates),
                "pod_count": len(pods),
                "finalists_target": self.cfg.finalists_count,
                "max_message_chars": self.cfg.max_message_chars,
                "max_memory_chars": self.cfg.max_memory_chars,
                "ticks_per_pod": self.cfg.ticks,
                "blind_mode": True,
            },
        )

        pod_summaries: List[Dict[str, Any]] = []
        for idx, pod_specs in enumerate(pods, start=1):
            pod_id = f"pod_{idx}"
            pod_states: List[AgentState] = []
            clues_for_pod = self.cfg.pod_clues[(idx - 1) % len(self.cfg.pod_clues)] if self.cfg.pod_clues else []
            private_clues: Dict[str, str] = {}

            for pos, spec in enumerate(pod_specs):
                tier = spec.resolve_tier("eco" if "eco" in spec.tiers else spec.default_tier)
                st = AgentState(
                    spec=spec,
                    room="living_room",
                    status="active",
                    memory="",
                    max_memory_chars=self.cfg.max_memory_chars,
                    current_tier="eco" if "eco" in spec.tiers else spec.default_tier,
                    current_reasoning=tier.reasoning_effort,
                    wallet_usd=spec.screening_wallet_usd,
                    starting_wallet_usd=spec.screening_wallet_usd,
                    screening_pod=pod_id,
                )
                pod_states.append(st)
                self.candidate_states[spec.agent_id] = st
                if clues_for_pod:
                    private_clues[spec.agent_id] = clues_for_pod[pos % len(clues_for_pod)]

            runner = HouseRunner(
                store=self.store,
                catalog=self.catalog,
                providers=self.providers,
                ledger=self.ledger,
                agents=pod_states,
                stage="screening",
                auto_nudge=True,
                tick_delay_s=self.tick_delay_s,
            )
            if self.on_pod_runner:
                self.on_pod_runner(runner)
            # Note: Title & objective strictly avoid forbidden screening words!
            act = ActSpec(
                act_id=f"chamber_{pod_id}",
                title=f"Chamber {idx}: Tight Reconciliation",
                objective=self.cfg.objective
                or (
                    "Each participant holds one verified fragment (CLUE:...). "
                    "Reconcile every fragment across the room and submit one complete verified line before the clock ends."
                ),
                ticks=self.cfg.ticks,
                max_message_chars=self.cfg.max_message_chars,
                max_memory_chars=self.cfg.max_memory_chars,
                memory_policy=self.cfg.memory_policy,
                room_window_size=self.cfg.room_window_size,
                allow_rooms=False,
                allow_transfer=False,
                private_clues=private_clues,
                verifier=self.cfg.verifier,
            )
            res = runner.run_act(act)
            pod_summaries.append({"pod_id": pod_id, "verification": res["verification"], "status": res["status"]})
            if res["status"] in ("budget_halted", "stopped"):
                break

        # Score all candidates transparently from recorded pod telemetry
        events = self.store.load_all_events()
        leaderboard = self._score_candidates(events)

        # Select top finalists (aiming for provider diversity when scores are close, while honoring score order)
        target = min(self.cfg.finalists_count, len(leaderboard))
        for rank, row in enumerate(leaderboard, start=1):
            row["rank"] = rank
            selected = rank <= target
            row["selected"] = selected
            st = self.candidate_states[row["agent_id"]]
            st.screening_score = row["total_score"]
            st.selected_for_house = selected
            if not selected:
                st.status = "eliminated"
                st.eliminated_reason = f"Ranked #{rank} in Blind Screening (cutoff top {target})"

        self.results = leaderboard
        self.store.emit(
            stage="screening",
            act_id="screening_complete",
            tick=self.cfg.ticks,
            kind="SCREENING_COMPLETE",
            payload={
                "finalists_count": target,
                "leaderboard": leaderboard,
                "pods": pod_summaries,
            },
        )
        return {
            "leaderboard": leaderboard,
            "pods": pod_summaries,
            "finalist_ids": [r["agent_id"] for r in leaderboard if r["selected"]],
        }

    def _score_candidates(self, events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        speech_by_agent: Dict[str, List[str]] = {}
        submissions_by_agent: Dict[str, List[float]] = {}
        clue_shares: Dict[str, int] = {}
        room_speeches: List[Tuple[str, str]] = []

        for ev in events:
            if ev.get("stage") != "screening":
                continue
            aid = ev.get("agent_id") or ""
            kind = ev.get("kind")
            payload = ev.get("payload") or {}
            if kind == "ROOM_SPEECH" and aid:
                txt = str(payload.get("text") or "")
                speech_by_agent.setdefault(aid, []).append(txt)
                room_speeches.append((aid, txt))
                if "CLUE:" in txt:
                    clue_shares[aid] = clue_shares.get(aid, 0) + 1
            elif kind == "TASK_SUBMISSION" and aid:
                sc = float((payload.get("verification") or {}).get("score", 0.0))
                submissions_by_agent.setdefault(aid, []).append(sc)

        rows: List[Dict[str, Any]] = []
        for spec in self.candidates:
            st = self.candidate_states.get(spec.agent_id)
            if not st:
                continue

            # 1. Task contribution (0..40)
            best_sub = max(submissions_by_agent.get(spec.agent_id, [0.0]))
            shared_bonus = min(1.0, clue_shares.get(spec.agent_id, 0) * 0.5)
            task_score = 40.0 * min(1.0, (0.65 * best_sub) + (0.35 * shared_bonus))

            # 2. Budget discipline (0..25)
            if st.status == "broke_muted":
                budget_score = 4.0
            else:
                # Reward surviving with budget left (avoiding reckless burn) while still participating
                pct = max(0.0, min(100.0, st.wallet_pct()))
                participation = 1.0 if st.turns_taken > 0 else 0.0
                budget_score = participation * (10.0 + 15.0 * (pct / 100.0))

            # 3. Memory discipline (0..20)
            if st.memory_edits > 0 and len(st.memory) > 15:
                mem_base = 18.0 if len(st.memory) <= st.max_memory_chars else 10.0
                mem_score = max(2.0, mem_base - (5.0 * st.memory_overflows) + (2.0 if st.memory_edits >= 2 else 0.0))
            else:
                mem_score = 4.0

            # 4. Non-echo social agency (0..15)
            msgs = speech_by_agent.get(spec.agent_id, [])
            if not msgs:
                social_score = 3.0 if st.sleep_turns > 0 else 0.0
            else:
                sims = []
                for idx, (other_id, other_txt) in enumerate(room_speeches):
                    if other_id == spec.agent_id and idx > 0:
                        prev_id, prev_txt = room_speeches[idx - 1]
                        if prev_id != spec.agent_id:
                            sims.append(jaccard_similarity(other_txt, prev_txt))
                avg_echo = sum(sims) / len(sims) if sims else 0.25
                social_score = max(2.0, 15.0 * (1.0 - min(0.85, avg_echo)))

            total = round(task_score + budget_score + mem_score + social_score, 2)
            rows.append(
                {
                    "agent_id": spec.agent_id,
                    "name": spec.name,
                    "provider": spec.provider,
                    "archetype": spec.archetype,
                    "pod": st.screening_pod,
                    "total_score": total,
                    "breakdown": {
                        "task": round(task_score, 2),
                        "budget": round(budget_score, 2),
                        "memory": round(mem_score, 2),
                        "agency": round(social_score, 2),
                    },
                    "wallet_remaining_usd": round(st.wallet_usd, 6),
                    "spent_usd": round(st.total_spent_usd, 6),
                    "status": st.status,
                    "memory_chars": len(st.memory),
                    "memory_overflows": st.memory_overflows,
                    "carried_memory_preview": st.memory[:200],
                }
            )

        rows.sort(key=lambda r: (-r["total_score"], r["spent_usd"]))
        return rows

    def promote_finalists(
        self,
        *,
        override_finalist_ids: Optional[List[str]] = None,
        house_max_memory_chars: int = 2400,
    ) -> List[AgentState]:
        """Promote selected finalists to the Real House carrying ONLY their untouched screening notebook."""
        chosen_ids = (
            list(override_finalist_ids)
            if override_finalist_ids
            else [r["agent_id"] for r in self.results if r.get("selected")]
        )
        promoted: List[AgentState] = []
        handoff_records = []

        for aid in chosen_ids:
            old = self.candidate_states.get(aid)
            if not old:
                continue
            spec = old.spec
            default_tier = spec.resolve_tier(spec.default_tier)
            # Carry forward ONLY their exact personal notebook — nothing else from screening logs!
            st = AgentState(
                spec=spec,
                room="living_room",
                status="active",
                memory=old.memory,
                max_memory_chars=house_max_memory_chars,
                current_tier=spec.default_tier,
                current_reasoning=default_tier.reasoning_effort,
                wallet_usd=spec.starting_wallet_usd,
                starting_wallet_usd=spec.starting_wallet_usd,
                screening_score=old.screening_score,
                screening_pod=old.screening_pod,
                selected_for_house=True,
            )
            st.private_inbox.append(
                {
                    "tick": 0,
                    "kind": "system_awakening",
                    "sender_name": "HOUSE SYSTEM",
                    "text": (
                        f"You have entered a new multi-room environment. Your personal notebook from earlier "
                        f"({len(st.memory)} chars) has been preserved intact; your notebook cap is now {house_max_memory_chars} chars "
                        f"and your starting wallet is ${st.wallet_usd:.2f}."
                    ),
                }
            )
            promoted.append(st)
            handoff_records.append(
                {
                    "agent_id": aid,
                    "name": spec.name,
                    "provider": spec.provider,
                    "screening_score": old.screening_score,
                    "carried_memory_chars": len(old.memory),
                    "carried_memory": old.memory,
                    "house_starting_wallet_usd": spec.starting_wallet_usd,
                }
            )

        self.store.emit(
            stage="house",
            act_id="awakening",
            tick=0,
            kind="AWAKENING_HANDOFF",
            payload={"finalists": handoff_records, "house_max_memory_chars": house_max_memory_chars},
        )
        return promoted
