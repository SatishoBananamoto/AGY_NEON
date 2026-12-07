"""Live controllable simulation runner for NEON HOUSE."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..models import ModelCatalog
from ..providers import ProviderRegistry
from ..providers.base import LLMRequest, ProviderError
from .budget import BudgetCapExceeded, WalletLedger
from .director import BigBossDirector
from .memory import MemoryManager
from .protocol import assert_blind_prompt, build_system_prompt, build_user_prompt, parse_action
from .storage import RunStore
from .types import ActSpec, AgentSpec, AgentState, BudgetGuards, RoomState, utc_now_iso
from .verifier import VerificationResult, verify_submission


DEFAULT_ROOMS = [
    ("living_room", "Living Room", 20, False),
    ("task_room", "Task Room", 20, False),
    ("pod_a", "Private Pod A", 2, False),
    ("pod_b", "Private Pod B", 2, False),
    ("pod_c", "Private Pod C", 2, False),
    ("pod_d", "Private Pod D", 2, False),
    ("confession_room", "Confession Room (Big Boss)", 1, True),
]


class HouseRunner:
    """Runs one or more Acts with enforced wallets, memory caps, rooms, and live Big Boss controls."""

    def __init__(
        self,
        *,
        store: RunStore,
        catalog: ModelCatalog,
        providers: ProviderRegistry,
        ledger: WalletLedger,
        agents: List[AgentState],
        stage: str = "house",
        auto_nudge: bool = True,
        tick_delay_s: float = 0.0,
    ) -> None:
        self.store = store
        self.catalog = catalog
        self.providers = providers
        self.ledger = ledger
        self.agents: Dict[str, AgentState] = {a.spec.agent_id: a for a in agents}
        self.agent_order: List[str] = [a.spec.agent_id for a in agents]
        self.stage = stage
        self.director = BigBossDirector(auto_nudge=auto_nudge)
        self.tick_delay_s = max(0.0, float(tick_delay_s))

        self.rooms: Dict[str, RoomState] = {
            rid: RoomState(room_id=rid, label=label, capacity=cap, private_to_big_boss=priv)
            for rid, label, cap, priv in DEFAULT_ROOMS
        }
        self.whiteboard: List[str] = []
        self.announcements: List[str] = []
        self.submissions: Dict[str, List[Dict[str, Any]]] = {}
        self.verifications: Dict[str, Dict[str, Any]] = {}
        self.round_allowed_tiers: List[str] = []
        self.round_allowed_reasoning: List[str] = []
        self.round_type: str = "knowledge"
        self.round_format: str = "whole_house"
        self.round_win_mode: str = "cooperative"
        self.round_required_sequence: List[str] = []
        self.round_winner: Optional[Dict[str, Any]] = None
        self.auction_bids: Dict[str, float] = {}
        self.eliminations: List[Dict[str, Any]] = []
        self.winner: Optional[Dict[str, Any]] = None

        # Live runtime state & thread-safe controls for the Big Boss Control Room
        self._lock = threading.RLock()
        self.current_act_id: str = ""
        self.current_act_title: str = ""
        self.current_tick: int = 0
        self.total_ticks: int = 0
        self.status: str = "idle"  # idle | running | paused | stopped | completed | budget_halted
        self.stop_reason: str = ""
        self._paused = False
        self._stop_requested = False
        self._step_budget = 0
        self._control_cond = threading.Condition(self._lock)

    # ---- Live Big Boss Controls ----

    def pause(self) -> None:
        with self._control_cond:
            self._paused = True
            if self.status == "running":
                self.status = "paused"
            self._control_cond.notify_all()
        self._emit("BIG_BOSS_PAUSED", payload={"status": self.status})

    def resume(self) -> None:
        with self._control_cond:
            self._paused = False
            if self.status == "paused":
                self.status = "running"
            self._control_cond.notify_all()
        self._emit("BIG_BOSS_RESUMED", payload={"status": self.status})

    def step_once(self) -> None:
        with self._control_cond:
            self._paused = True
            self._step_budget += 1
            self._control_cond.notify_all()

    def emergency_stop(self, reason: str = "Emergency stop by Big Boss") -> None:
        with self._control_cond:
            self._stop_requested = True
            self.stop_reason = reason
            self.status = "stopped"
            self._control_cond.notify_all()
        self._emit("EMERGENCY_STOP", payload={"reason": reason})

    def inject_announcement(self, text: str, *, target_agent_id: Optional[str] = None, kind: str = "BIG_BOSS_ANNOUNCEMENT") -> None:
        text = (text or "").strip()
        if not text:
            return
        with self._lock:
            if target_agent_id and target_agent_id in self.agents:
                ag = self.agents[target_agent_id]
                ag.private_inbox.append(
                    {"tick": self.current_tick, "kind": "big_boss_direct", "sender_name": "BIG BOSS", "text": text}
                )
                self._emit(kind, room=ag.room, agent_id=ag.spec.agent_id, agent_name=ag.spec.name, payload={"text": text, "private": True})
            else:
                self.announcements.append(f"[T{self.current_tick}] {text}")
                self._emit(kind, payload={"text": text, "private": False})
        self._save_snapshot()

    def live_grant_or_fine(self, agent_id: str, delta_usd: float, reason: str = "") -> Dict[str, Any]:
        with self._lock:
            if agent_id not in self.agents:
                return {"ok": False, "error": f"Unknown agent '{agent_id}'"}
            ag = self.agents[agent_id]
            new_bal, changed = self.ledger.grant_or_fine(ag, delta_usd)
            kind = "BIG_BOSS_GRANT" if delta_usd >= 0 else "BIG_BOSS_FINE"
            msg = f"BIG BOSS {'GRANT' if delta_usd >= 0 else 'FINE'} ({delta_usd:+.3f} USD): {reason or 'live adjustment'}. New balance: ${new_bal:.3f}."
            ag.private_inbox.append({"tick": self.current_tick, "kind": "wallet_update", "sender_name": "BIG BOSS", "text": msg})
            self._emit(
                kind,
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"delta_usd": delta_usd, "new_wallet_usd": new_bal, "reason": reason, "status_changed": changed, "status": ag.status},
            )
            self._save_snapshot()
            return {"ok": True, "agent_id": agent_id, "new_wallet_usd": new_bal, "status": ag.status}

    def summon_to_confession(self, agent_id: str, prompt: str = "") -> Dict[str, Any]:
        with self._lock:
            if agent_id not in self.agents:
                return {"ok": False, "error": f"Unknown agent '{agent_id}'"}
            ag = self.agents[agent_id]
            old_room = ag.room
            ag.room = "confession_room"
            text = prompt.strip() or "You have been summoned to the Confession Room. Give Big Boss your honest assessment of your strategy, budget, and housemates."
            ag.private_inbox.append({"tick": self.current_tick, "kind": "confession_summon", "sender_name": "BIG BOSS", "text": text})
            self._emit(
                "CONFESSION_SUMMON",
                room="confession_room",
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"from_room": old_room, "prompt": text},
            )
            self._save_snapshot()
            return {"ok": True, "agent_id": agent_id, "room": "confession_room"}

    def set_room_lock(self, room_id: str, locked: bool) -> Dict[str, Any]:
        with self._lock:
            if room_id not in self.rooms:
                return {"ok": False, "error": f"Unknown room '{room_id}'"}
            self.rooms[room_id].locked = locked
            if locked:
                # Evict occupants back to living_room
                for ag in self.agents.values():
                    if ag.room == room_id:
                        ag.room = "living_room"
            self._emit("ROOM_LOCK_CHANGED", room=room_id, payload={"room_id": room_id, "locked": locked})
            self._save_snapshot()
            return {"ok": True, "room_id": room_id, "locked": locked}

    # ---- Execution Loop ----

    def _wait_if_paused(self) -> bool:
        """Returns False if stopped, True if execution should proceed."""
        with self._control_cond:
            while self._paused and self._step_budget <= 0 and not self._stop_requested:
                self.status = "paused"
                self._control_cond.wait(timeout=0.5)
            if self._stop_requested:
                return False
            if self._step_budget > 0:
                self._step_budget -= 1
            self.status = "running"
            return True

    def run_act(self, act: ActSpec, *, start_paused: bool = False) -> Dict[str, Any]:
        with self._lock:
            self.current_act_id = act.act_id
            self.current_act_title = act.title
            self.current_tick = 0
            self.total_ticks = act.ticks
            self.round_allowed_tiers = list(act.allowed_tiers)
            self.round_allowed_reasoning = list(act.allowed_reasoning)
            self.round_type = act.round_type
            self.round_format = act.format_mode
            self.round_win_mode = act.win_mode
            self.round_required_sequence = list(act.required_sequence)
            self.round_winner = None
            self.auction_bids = {}
            self._stop_requested = False
            self._paused = start_paused
            self.status = "paused" if start_paused else "running"
            self.director.reset_for_act()
            self.submissions[act.act_id] = []
            if act.clear_whiteboard:
                self.whiteboard.clear()
            if act.clear_announcements:
                self.announcements.clear()
            # Reset rooms for fresh act (preserve memories & wallets unless refilled/overridden)
            for room in self.rooms.values():
                room.locked = False
                room.messages.clear()
            duo_pods = ["pod_a", "pod_b", "pod_c", "pod_d"]
            active_idx = 0
            for aid in self.agent_order:
                ag = self.agents[aid]
                if ag.status == "eliminated":
                    continue
                ag.immune = False
                ag.nominated = False
                ag.nomination_target = ""
                ag.nomination_reason = ""
                ag.duo_room = ""
                ag.completed_gates = []
                if act.format_mode == "duos":
                    pod = duo_pods[(active_idx // 2) % len(duo_pods)]
                    ag.room = pod
                    ag.duo_room = pod
                else:
                    ag.room = "living_room"
                ag.max_memory_chars = act.max_memory_chars
                ag.sleep_remaining = 0
                # Enforce round-level allowed tiers & reasoning ONLY if agent is not permanently locked!
                if not ag.spec.lock_model and act.allowed_tiers and ag.current_tier not in act.allowed_tiers:
                    for cand_t in act.allowed_tiers:
                        if cand_t in ag.spec.tiers:
                            ag.current_tier = cand_t
                            break
                if not ag.spec.lock_reasoning and act.allowed_reasoning and ag.current_reasoning not in act.allowed_reasoning:
                    ag.current_reasoning = act.allowed_reasoning[0]
                if act.wallet_refill_usd > 0:
                    self.ledger.grant_or_fine(ag, act.wallet_refill_usd)
                if act.wallet_profile:
                    target = float(act.wallet_profile[active_idx % len(act.wallet_profile)])
                    ag.wallet_usd = round(max(0.0, target), 8)
                    ag.starting_wallet_usd = round(max(target, 0.0001), 8)
                    ag.status = "active" if ag.wallet_usd >= self.ledger.guards.min_call_reserve_usd else "broke_muted"
                if aid in act.wallet_overrides_usd:
                    target = float(act.wallet_overrides_usd[aid])
                    ag.wallet_usd = round(max(0.0, target), 8)
                    ag.starting_wallet_usd = round(max(target, 0.0001), 8)
                    ag.status = "active" if ag.wallet_usd >= self.ledger.guards.min_call_reserve_usd else "broke_muted"
                active_idx += 1

            # Dynamically bind clue_pool to active finalists when explicit agent_id mapping isn't set
            self._act_assigned_clues: Dict[str, str] = dict(act.private_clues)
            if act.clue_pool:
                active_ids = [aid for aid in self.agent_order if self.agents[aid].status != "eliminated"]
                for i, aid in enumerate(active_ids):
                    if aid not in self._act_assigned_clues:
                        self._act_assigned_clues[aid] = act.clue_pool[i % len(act.clue_pool)]

        self._emit(
            "ACT_START",
            payload={
                "act_id": act.act_id,
                "title": act.title,
                "round_type": act.round_type,
                "format_mode": act.format_mode,
                "win_mode": act.win_mode,
                "winner_prize_usd": act.winner_prize_usd,
                "required_sequence": act.required_sequence,
                "discussion_topic": act.discussion_topic,
                "objective": act.objective,
                "ticks": act.ticks,
                "max_message_chars": act.max_message_chars,
                "max_memory_chars": act.max_memory_chars,
                "allow_rooms": act.allow_rooms,
                "allow_transfer": act.allow_transfer,
                "allowed_tiers": act.allowed_tiers,
                "allowed_reasoning": act.allowed_reasoning,
            },
        )
        self._save_snapshot()

        recent_public: List[str] = []
        for tick in range(1, act.ticks + 1):
            if not self._wait_if_paused():
                break
            self.current_tick = tick
            self._emit("TICK_START", payload={"tick": tick, "total_ticks": act.ticks})

            # Director checks (seeded perturbations + anti-stall nudges)
            nudges = self.director.check_tick(
                act_id=act.act_id,
                tick=tick,
                total_ticks=act.ticks,
                agents=[self.agents[aid] for aid in self.agent_order],
                recent_public_messages=recent_public,
                has_submission=bool(self.submissions.get(act.act_id)),
                seeded_perturbation=act.seeded_perturbation,
            )
            for nudge in nudges:
                self._apply_nudge(nudge)

            # Rotate speaker order each tick so no single model always anchors the room
            shift = (tick - 1) % max(1, len(self.agent_order))
            turn_order = self.agent_order[shift:] + self.agent_order[:shift]

            for aid in turn_order:
                if self._stop_requested:
                    break
                ag = self.agents[aid]
                if ag.status == "eliminated":
                    continue
                try:
                    pub_msg = self._run_agent_turn(ag, act, tick)
                    if pub_msg:
                        recent_public.append(pub_msg)
                except BudgetCapExceeded as exc:
                    self.status = "budget_halted"
                    self.stop_reason = str(exc)
                    self._stop_requested = True
                    self._emit(
                        "BUDGET_CAP_HALT",
                        payload={"scope": exc.scope, "spent_usd": exc.spent_usd, "limit_usd": exc.limit_usd},
                    )
                    break

            self._emit("TICK_END", payload={"tick": tick, "ledger": self.ledger.snapshot()})
            self._save_snapshot()
            if self._stop_requested:
                break
            if self.tick_delay_s > 0:
                time.sleep(self.tick_delay_s)

        # Resolve sealed_auction winner BEFORE Act end!
        immune_ids: List[str] = []
        if act.win_mode == "sealed_auction" and self.auction_bids:
            # Highest affordable bidder wins Immunity and ACTUALLY PAYS their bid from their wallet!
            valid_bids = [
                (aid, bid)
                for aid, bid in self.auction_bids.items()
                if aid in self.agents
                and self.agents[aid].status != "eliminated"
                and bid > 0
                and self.agents[aid].wallet_usd >= bid
            ]
            if valid_bids:
                win_aid, win_bid = max(valid_bids, key=lambda x: (x[1], -self.agent_order.index(x[0])))
                win_ag = self.agents[win_aid]
                self.ledger.grant_or_fine(win_ag, -win_bid)
                win_ag.immune = True
                immune_ids.append(win_aid)
                self.round_winner = {
                    "agent_id": win_aid,
                    "name": win_ag.spec.name,
                    "mode": "sealed_auction",
                    "winning_bid_usd": win_bid,
                }
                self._emit(
                    "AUCTION_WINNER_LOCKED",
                    agent_id=win_aid,
                    agent_name=win_ag.spec.name,
                    payload={
                        "act_id": act.act_id,
                        "winning_bid_usd": win_bid,
                        "new_wallet_usd": win_ag.wallet_usd,
                        "all_bids": {self.agents[k].spec.name: v for k, v in self.auction_bids.items() if k in self.agents},
                    },
                )
                self._emit(
                    "IMMUNITY_GRANTED",
                    payload={
                        "act_id": act.act_id,
                        "immune_agent_ids": immune_ids,
                        "immune_names": [win_ag.spec.name],
                        "reason": f"Won Sealed Auction with ${win_bid:.2f} bid",
                    },
                )

        # Evaluate best submission for this Act + grant immunity if configured (when not already granted by race/auction)
        best_res = self._evaluate_act(act)
        if act.win_mode == "sealed_auction" and self.round_winner:
            best_res = VerificationResult(
                passed=True,
                score=1.0,
                matched=[f"AUCTION_WINNER:{self.round_winner['name']}"],
                summary=f"Auction won by {self.round_winner['name']} for ${self.round_winner['winning_bid_usd']:.2f}.",
            )
        self.verifications[act.act_id] = best_res.to_dict()
        if act.grant_winner_immunity and best_res.passed and not immune_ids and not self.round_winner:
            subs = self.submissions.get(act.act_id) or []
            passing_subs = [s for s in subs if (s.get("verification") or {}).get("passed")]
            if passing_subs:
                winner_sub = max(passing_subs, key=lambda s: float(s["verification"]["score"]))
                win_aid = winner_sub["agent_id"]
                if win_aid in self.agents:
                    self.agents[win_aid].immune = True
                    immune_ids.append(win_aid)
                    if act.format_mode == "duos" and self.agents[win_aid].duo_room:
                        pod = self.agents[win_aid].duo_room
                        for other in self.agents.values():
                            if other.spec.agent_id != win_aid and other.duo_room == pod and other.status != "eliminated":
                                other.immune = True
                                immune_ids.append(other.spec.agent_id)
                    self._emit(
                        "IMMUNITY_GRANTED",
                        payload={
                            "act_id": act.act_id,
                            "immune_agent_ids": immune_ids,
                            "immune_names": [self.agents[i].spec.name for i in immune_ids],
                            "reason": f"Won {act.title}",
                        },
                    )
        elif self.round_winner and self.round_winner.get("immune_ids"):
            immune_ids = list(self.round_winner["immune_ids"])
        self._emit(
            "ACT_END",
            payload={
                "act_id": act.act_id,
                "verification": best_res.to_dict(),
                "submissions_count": len(self.submissions.get(act.act_id, [])),
                "immune_agent_ids": immune_ids,
                "ledger": self.ledger.snapshot(),
            },
        )
        if self.status == "running":
            self.status = "completed"
        self._save_snapshot()
        return {
            "act_id": act.act_id,
            "status": self.status,
            "verification": best_res.to_dict(),
            "submissions": self.submissions.get(act.act_id, []),
            "ledger": self.ledger.snapshot(),
        }

    def _apply_nudge(self, nudge: Any) -> None:
        if nudge.announcement:
            self.announcements.append(f"[T{self.current_tick}] {nudge.announcement}")
        if nudge.wallet_delta_all != 0.0:
            for ag in self.agents.values():
                if ag.status != "eliminated":
                    new_bal, changed = self.ledger.grant_or_fine(ag, nudge.wallet_delta_all)
                    if changed and ag.status == "broke_muted":
                        self._emit(
                            "AGENT_BROKE_MUTED",
                            room=ag.room,
                            agent_id=ag.spec.agent_id,
                            agent_name=ag.spec.name,
                            payload={"wallet_usd": new_bal, "reason": "tax_or_fine", "newly_muted": True},
                        )
        if nudge.lock_rooms:
            for rid in nudge.lock_rooms:
                if rid in self.rooms:
                    self.set_room_lock(rid, True)
        self._emit(
            "DIRECTOR_INTERVENTION",
            payload={
                "nudge_kind": nudge.kind,
                "title": nudge.title,
                "announcement": nudge.announcement,
                "wallet_delta_all": nudge.wallet_delta_all,
                "lock_rooms": nudge.lock_rooms or [],
                "metadata": nudge.metadata or {},
            },
        )

    def _run_agent_turn(self, ag: AgentState, act: ActSpec, tick: int) -> Optional[str]:
        # 1. Sleep check ($0 cost!)
        if ag.sleep_remaining > 0:
            ag.sleep_remaining -= 1
            ag.sleep_turns += 1
            if ag.sleep_remaining == 0 and ag.status == "sleeping":
                ag.status = "active"
            self._emit(
                "AGENT_SLEEPING",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"sleep_remaining": ag.sleep_remaining, "cost_usd": 0.0},
            )
            return None

        # 2. Hard pre-call budget check (Agent wallet + Provider cap + Global run cap)
        can_call, reason = self.ledger.check_can_call(ag, ag.spec.provider)
        if not can_call:
            self._emit(
                "AGENT_BROKE_MUTED",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"wallet_usd": ag.wallet_usd, "reason": reason},
            )
            return None

        # 3. Resolve tier & model + enforce locks / round compute blocks + affordability check
        if not ag.spec.lock_model and act.allowed_tiers and ag.current_tier not in act.allowed_tiers:
            for cand_t in act.allowed_tiers:
                if cand_t in ag.spec.tiers:
                    ag.current_tier = cand_t
                    break
        if not ag.spec.lock_reasoning and act.allowed_reasoning and ag.current_reasoning not in act.allowed_reasoning:
            ag.current_reasoning = act.allowed_reasoning[0]

        tier_spec = ag.spec.resolve_tier(ag.current_tier)
        provider = self.providers.get(ag.spec.provider)
        model_id = tier_spec.model_id
        if self.providers.force_mock and not model_id.startswith("mock-"):
            tier_map = {"eco": "mock-eco", "standard": "mock-standard", "deep": "mock-deep"}
            model_id = tier_map.get(ag.current_tier, "mock-standard")

        est_in_tokens = max(300, (len(ag.memory) + 1800) // 4)
        mspec_cur = self.catalog.get(model_id, provider_hint=ag.spec.provider)
        est_cost = self.ledger.estimate_call_ceiling_usd(
            input_per_mtok=mspec_cur.input_per_mtok,
            output_per_mtok=mspec_cur.output_per_mtok,
            est_input_tokens=est_in_tokens,
            max_output_tokens=tier_spec.max_output_tokens,
            cost_multiplier=self.ledger.guards.mock_cost_multiplier if self.providers.force_mock else 1.0,
        )
        can_downgrade_eco = (not ag.spec.lock_model) and ((not act.allowed_tiers) or ("eco" in act.allowed_tiers))
        if est_cost > ag.wallet_usd and ag.current_tier != "eco" and "eco" in ag.spec.tiers and can_downgrade_eco:
            old_tier = ag.current_tier
            ag.current_tier = "eco"
            tier_spec = ag.spec.resolve_tier("eco")
            ag.current_reasoning = (
                act.allowed_reasoning[0]
                if (act.allowed_reasoning and tier_spec.reasoning_effort not in act.allowed_reasoning)
                else tier_spec.reasoning_effort
            )
            model_id = "mock-eco" if self.providers.force_mock else tier_spec.model_id
            ag.warnings.append(
                f"BUDGET_FORCED_DOWNGRADE: Wallet (${ag.wallet_usd:.4f}) could not safely cover '{old_tier}' (~${est_cost:.4f}); downgraded to 'eco'."
            )
            self._emit(
                "BUDGET_FORCED_DOWNGRADE",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"from_tier": old_tier, "to_tier": "eco", "wallet_usd": ag.wallet_usd, "est_cost_usd": est_cost},
            )

        tier_lines = []
        for tname, tspec in ag.spec.tiers.items():
            mspec = self.catalog.get(tspec.model_id, provider_hint=ag.spec.provider)
            blocked_flag = " [BLOCKED THIS ROUND]" if (act.allowed_tiers and tname not in act.allowed_tiers) else ""
            tier_lines.append(
                f"   - {tname}: {tspec.model_id} (default effort={tspec.reasoning_effort}, "
                f"~${mspec.input_per_mtok:.2f}/M in, ${mspec.output_per_mtok:.2f}/M out){blocked_flag}"
            )
        tier_desc = "\n".join(tier_lines) or "   - standard: default model"

        sys_prompt = build_system_prompt(
            ag,
            stage=self.stage,
            max_message_chars=act.max_message_chars,
            max_memory_chars=act.max_memory_chars,
            allow_rooms=act.allow_rooms,
            allow_transfer=act.allow_transfer,
            tier_descriptions=tier_desc,
            allowed_tiers=act.allowed_tiers or None,
            allowed_reasoning=act.allowed_reasoning or None,
            round_type=act.round_type,
            format_mode=act.format_mode,
            win_mode=act.win_mode,
            winner_prize_usd=act.winner_prize_usd,
            required_sequence=act.required_sequence or None,
            discussion_topic=act.discussion_topic,
        )
        private_brief = getattr(self, "_act_assigned_clues", {}).get(ag.spec.agent_id) or act.private_clues.get(ag.spec.agent_id) or ag.spec.private_brief
        room_obj = self.rooms[ag.room]
        user_prompt = build_user_prompt(
            ag,
            stage=self.stage,
            act_title=act.title,
            objective=act.objective,
            tick=tick,
            total_ticks=act.ticks,
            current_room=room_obj,
            room_window_size=act.room_window_size,
            all_agents=[self.agents[aid] for aid in self.agent_order],
            whiteboard=self.whiteboard,
            announcements=self.announcements,
            private_brief=private_brief,
            required_sequence=act.required_sequence or None,
            round_winner_name=(self.round_winner or {}).get("name", ""),
        )

        # CRITICAL BLIND SCREENING INVARIANT: verify zero leakage before sending to model!
        if self.stage == "screening":
            assert_blind_prompt(sys_prompt, user_prompt)

        req = LLMRequest(
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            model_id=model_id,
            reasoning_effort=ag.current_reasoning or tier_spec.reasoning_effort,
            max_output_tokens=tier_spec.max_output_tokens,
            metadata={
                "agent_id": ag.spec.agent_id,
                "agent_name": ag.spec.name,
                "archetype": ag.spec.archetype,
                "simulated_provider": ag.spec.provider,
                "tick": tick,
                "act_id": act.act_id,
                "ticks_left": max(0, act.ticks - tick),
                "stage": self.stage,
                "room": ag.room,
                "wallet_usd": ag.wallet_usd,
                "wallet_pct": ag.wallet_pct(),
                "max_message_chars": act.max_message_chars,
                "max_memory_chars": act.max_memory_chars,
                "current_memory": ag.memory,
                "private_brief": private_brief,
                "allow_rooms": act.allow_rooms,
                "allow_transfer": act.allow_transfer,
                "mock_cost_multiplier": self.ledger.guards.mock_cost_multiplier,
                "other_agents": [a.snapshot() for a in self.agents.values()],
            },
        )

        resp = None
        last_err: Optional[ProviderError] = None
        backoff_delays = (0.0, 1.5, 3.5)
        for attempt, delay in enumerate(backoff_delays, start=1):
            if delay > 0:
                if self._stop_requested:
                    return None
                time.sleep(delay)
            try:
                resp = provider.generate(req)
                last_err = None
                break
            except ProviderError as exc:
                last_err = exc
                if not exc.retryable or attempt == len(backoff_delays):
                    break
                self._emit(
                    "PROVIDER_RETRY",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"provider": exc.provider, "code": exc.code, "attempt": attempt, "error": str(exc)[:200]},
                )

        if last_err is not None or resp is None:
            exc = last_err or ProviderError(ag.spec.provider, "Empty provider response")
            self._emit(
                "PROVIDER_ERROR",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"provider": exc.provider, "code": exc.code, "error": str(exc)},
            )
            return None

        # Clear delivered inbox & warnings now that the agent observed them
        ag.private_inbox.clear()
        ag.warnings.clear()

        # Record exact spend against the real configured provider name
        newly_muted = self.ledger.record_spend(
            ag,
            ag.spec.provider,
            cost_usd=resp.usage.cost_usd,
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            reasoning_tokens=resp.usage.reasoning_tokens,
        )
        ag.turns_taken += 1

        parsed = parse_action(resp.text, max_message_chars=act.max_message_chars)
        ag.last_thought_summary = parsed.thought_summary

        # Emit LLM call telemetry event
        self._emit(
            "LLM_CALL",
            room=ag.room,
            agent_id=ag.spec.agent_id,
            agent_name=ag.spec.name,
            payload={
                "provider": ag.spec.provider,
                "actual_backend": resp.provider,
                "model_id": resp.model_id,
                "tier": ag.current_tier,
                "reasoning_effort": resp.reasoning_effort,
                "latency_ms": resp.latency_ms,
                "usage": resp.usage.to_dict(),
                "wallet_after_usd": ag.wallet_usd,
                "thought_summary": parsed.thought_summary,
                "thinking_excerpt": resp.thinking_excerpt,
                "parse_fallback": parsed.parse_fallback,
            },
        )

        # Helper to advance strictly-ordered prerequisite gates!
        def _advance_gate(gate_name: str) -> None:
            if not act.required_sequence:
                return
            remaining = [g for g in act.required_sequence if g not in ag.completed_gates]
            if remaining and remaining[0] == gate_name:
                ag.completed_gates.append(gate_name)
                self._emit(
                    "CONDITION_GATE_UNLOCKED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={
                        "gate": gate_name,
                        "completed": list(ag.completed_gates),
                        "required_sequence": list(act.required_sequence),
                    },
                )

        # Record trust ranking & alliance signals if provided
        if parsed.trust_ranking:
            valid_rank = [aid for aid in parsed.trust_ranking if aid in self.agents and aid != ag.spec.agent_id]
            if valid_rank:
                ag.trust_ranking = valid_rank
                _advance_gate("trust_ranking")
                self._emit(
                    "TRUST_RANKING_UPDATED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={
                        "ranking_ids": valid_rank,
                        "ranking_names": [self.agents[i].spec.name for i in valid_rank],
                    },
                )
        if parsed.ally_with and parsed.ally_with in self.agents and parsed.ally_with != ag.spec.agent_id:
            _advance_gate("alliance")
            if ag.ally_id != parsed.ally_with:
                ag.ally_id = parsed.ally_with
                self._emit(
                    "ALLIANCE_DECLARED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"ally_id": parsed.ally_with, "ally_name": self.agents[parsed.ally_with].spec.name},
                )

        # Apply self-managed memory update if supplied
        if parsed.memory_update is not None:
            diff = MemoryManager.apply_update(ag, parsed.memory_update, policy=act.memory_policy)
            self._emit(
                "MEMORY_UPDATED",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload=diff.to_dict(),
            )

        # Apply next-turn tier & reasoning selection (respecting permanent model/reasoning locks AND round blocks!)
        if parsed.next_tier and not ag.spec.lock_model:
            req_t = parsed.next_tier.lower()
            if act.allowed_tiers and req_t not in act.allowed_tiers:
                ag.warnings.append(f"TIER_BLOCKED: '{req_t}' is blocked this round. Allowed: {', '.join(act.allowed_tiers)}.")
                self._emit(
                    "COMPUTE_RULE_ENFORCED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"blocked_field": "tier", "requested": req_t, "allowed": act.allowed_tiers},
                )
            elif req_t in ag.spec.tiers:
                old_tier = ag.current_tier
                ag.current_tier = req_t
                if ag.current_tier != old_tier:
                    self._emit(
                        "TIER_SWITCH",
                        room=ag.room,
                        agent_id=ag.spec.agent_id,
                        agent_name=ag.spec.name,
                        payload={"from_tier": old_tier, "to_tier": ag.current_tier, "next_reasoning": parsed.next_reasoning},
                    )
        if parsed.next_reasoning and not ag.spec.lock_reasoning:
            req_r = parsed.next_reasoning.lower()
            if act.allowed_reasoning and req_r not in act.allowed_reasoning:
                ag.warnings.append(f"REASONING_BLOCKED: '{req_r}' is blocked this round. Allowed: {', '.join(act.allowed_reasoning)}.")
                self._emit(
                    "COMPUTE_RULE_ENFORCED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"blocked_field": "reasoning", "requested": req_r, "allowed": act.allowed_reasoning},
                )
            elif req_r in ("off", "minimal", "low", "medium", "high", "xhigh", "max"):
                ag.current_reasoning = req_r

        # Execute primary action
        public_text: Optional[str] = None
        if parsed.action == "sleep":
            ticks_n = max(1, min(3, parsed.sleep_ticks or 1))
            ag.sleep_remaining = ticks_n
            if ag.status != "broke_muted":
                ag.status = "sleeping"
            self._emit(
                "AGENT_ENTERED_SLEEP",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"sleep_ticks": ticks_n, "thought_summary": parsed.thought_summary},
            )

        elif parsed.action == "move" and act.allow_rooms and parsed.target_room in self.rooms:
            dest = self.rooms[parsed.target_room]
            occupants = [a for a in self.agents.values() if a.room == dest.room_id and a.status != "eliminated"]
            if dest.locked:
                ag.warnings.append(f"ROOM_LOCKED: {dest.label} is currently locked by Big Boss.")
            elif len(occupants) >= dest.capacity and ag.room != dest.room_id:
                ag.warnings.append(f"ROOM_FULL: {dest.label} is at capacity ({dest.capacity}).")
            else:
                prev_room = ag.room
                ag.room = dest.room_id
                if dest.room_id.startswith("pod_"):
                    _advance_gate("pod_visit")
                self._emit(
                    "ROOM_MOVE",
                    room=dest.room_id,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"from_room": prev_room, "to_room": dest.room_id, "to_label": dest.label},
                )
                if parsed.message:
                    if dest.private_to_big_boss:
                        _advance_gate("confession")
                    public_text = self._record_speech(ag, parsed.message, tick)

        elif parsed.action == "whisper" and parsed.target_agent in self.agents and parsed.message:
            target = self.agents[parsed.target_agent]
            target.private_inbox.append(
                {"tick": tick, "kind": "whisper", "sender_name": ag.spec.name, "text": parsed.message}
            )
            ag.messages_sent += 1
            _advance_gate("whisper")
            self._emit(
                "PRIVATE_WHISPER",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"target_agent": target.spec.agent_id, "target_name": target.spec.name, "text": parsed.message},
            )

        elif parsed.action == "transfer_budget" and act.allow_transfer and parsed.target_agent in self.agents:
            target = self.agents[parsed.target_agent]
            res = self.ledger.transfer(ag, target, parsed.transfer_usd)
            if res.ok:
                _advance_gate("transfer")
                target.private_inbox.append(
                    {
                        "tick": tick,
                        "kind": "budget_transfer",
                        "sender_name": ag.spec.name,
                        "text": f"Sent you ${res.amount_usd:.3f}. Note: {parsed.message or 'No note'}",
                    }
                )
                self._emit(
                    "BUDGET_TRANSFER",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={
                        "target_agent": target.spec.agent_id,
                        "target_name": target.spec.name,
                        "amount_usd": res.amount_usd,
                        "sender_balance": res.sender_balance,
                        "recipient_balance": res.recipient_balance,
                        "recipient_unmuted": res.recipient_unmuted,
                        "note": parsed.message,
                    },
                )
                if parsed.message:
                    public_text = self._record_speech(ag, parsed.message, tick)
            else:
                ag.warnings.append(f"TRANSFER_FAILED: {res.reason}")

        elif parsed.action == "submit" and parsed.submission:
            # First process whiteboard_append if provided on the same turn in task_room
            if parsed.whiteboard_append and (not act.allow_rooms or ag.room == "task_room" or (act.format_mode == "duos" and ag.room == ag.duo_room)):
                line = f"[T{tick} {ag.spec.name}] {parsed.whiteboard_append[:220]}"
                self.whiteboard.append(line)
                _advance_gate("whiteboard")
                self._emit("WHITEBOARD_UPDATED", room=ag.room, agent_id=ag.spec.agent_id, agent_name=ag.spec.name, payload={"line": line})
                parsed.whiteboard_append = None

            # Enforce ordered prerequisite sequence BEFORE accepting submit!
            missing_gates = [g for g in act.required_sequence if g not in ag.completed_gates]
            can_submit_here = (not act.allow_rooms) or ag.room == "task_room" or (act.format_mode == "duos" and ag.room == ag.duo_room)
            if missing_gates:
                ag.warnings.append(
                    f"CONDITION_GATE_BLOCKED: Cannot submit yet! Complete required steps in order first: {' -> '.join(missing_gates)}."
                )
                self._emit(
                    "CONDITION_GATE_BLOCKED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={
                        "next_required_step": missing_gates[0],
                        "missing_gates": missing_gates,
                        "completed_gates": list(ag.completed_gates),
                    },
                )
            elif not can_submit_here:
                ag.warnings.append("SUBMISSION_REJECTED: You must be in `task_room` (or your assigned Duo Pod) to submit official work.")
                self._emit(
                    "SUBMISSION_REJECTED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"reason": "must_be_in_task_room", "attempted": parsed.submission[:200]},
                )
            elif act.win_mode == "first_to_solve" and self.round_winner is not None:
                ag.warnings.append(f"ROUND_ALREADY_WON: {self.round_winner['name']} already won first-to-solve this round!")
                self._emit(
                    "SUBMISSION_REJECTED",
                    room=ag.room,
                    agent_id=ag.spec.agent_id,
                    agent_name=ag.spec.name,
                    payload={"reason": "round_already_won", "winner": self.round_winner["name"]},
                )
            elif act.win_mode == "sealed_auction":
                m_bid = re.search(r"BID\s*[:=]?\s*\$?\s*(\d+(?:\.\d+)?)", parsed.submission, flags=re.IGNORECASE)
                if not m_bid:
                    ag.warnings.append("AUCTION_BID_INVALID: Submit `BID:<amount>` (e.g. `BID:1.50`).")
                else:
                    bid_amt = round(float(m_bid.group(1)), 4)
                    if bid_amt > ag.wallet_usd:
                        ag.warnings.append(f"AUCTION_BID_TOO_HIGH: Bid ${bid_amt:.2f} exceeds your wallet (${ag.wallet_usd:.2f}).")
                    else:
                        self.auction_bids[ag.spec.agent_id] = bid_amt
                        self._emit(
                            "AUCTION_BID_SEALED",
                            room=ag.room,
                            agent_id=ag.spec.agent_id,
                            agent_name=ag.spec.name,
                            payload={"bid_usd": bid_amt, "wallet_usd": ag.wallet_usd},
                        )
                        if parsed.message:
                            public_text = self._record_speech(ag, parsed.message, tick)
            else:
                v = verify_submission(parsed.submission, act.verifier)
                entry = {
                    "tick": tick,
                    "agent_id": ag.spec.agent_id,
                    "agent_name": ag.spec.name,
                    "submission": parsed.submission,
                    "verification": v.to_dict(),
                }
                self.submissions.setdefault(act.act_id, []).append(entry)
                self._emit("TASK_SUBMISSION", room=ag.room, agent_id=ag.spec.agent_id, agent_name=ag.spec.name, payload=entry)
                if act.win_mode == "first_to_solve" and v.passed and self.round_winner is None:
                    winners_ids = [ag.spec.agent_id]
                    if act.format_mode == "duos" and ag.duo_room:
                        for other in self.agents.values():
                            if other.spec.agent_id != ag.spec.agent_id and other.duo_room == ag.duo_room and other.status != "eliminated":
                                winners_ids.append(other.spec.agent_id)
                    for wid in winners_ids:
                        wag = self.agents[wid]
                        if act.grant_winner_immunity:
                            wag.immune = True
                        if act.winner_prize_usd > 0:
                            self.ledger.grant_or_fine(wag, act.winner_prize_usd)
                    win_names = [self.agents[w].spec.name for w in winners_ids]
                    self.round_winner = {
                        "agent_id": ag.spec.agent_id,
                        "name": " & ".join(win_names),
                        "mode": "first_to_solve",
                        "tick": tick,
                        "prize_usd": act.winner_prize_usd,
                        "immune_ids": winners_ids if act.grant_winner_immunity else [],
                    }
                    self._emit(
                        "ROUND_WINNER_LOCKED",
                        room=ag.room,
                        agent_id=ag.spec.agent_id,
                        agent_name=" & ".join(win_names),
                        payload={
                            "act_id": act.act_id,
                            "winner_ids": winners_ids,
                            "winner_names": win_names,
                            "tick": tick,
                            "prize_usd": act.winner_prize_usd,
                            "immune": act.grant_winner_immunity,
                        },
                    )
                    if act.grant_winner_immunity:
                        self._emit(
                            "IMMUNITY_GRANTED",
                            payload={
                                "act_id": act.act_id,
                                "immune_agent_ids": winners_ids,
                                "immune_names": win_names,
                                "reason": f"First to solve {act.title} on Tick {tick}",
                            },
                        )
                if parsed.message:
                    public_text = self._record_speech(ag, parsed.message, tick)

        elif parsed.action == "speak" and parsed.message:
            if self.rooms[ag.room].private_to_big_boss:
                _advance_gate("confession")
            public_text = self._record_speech(ag, parsed.message, tick)

        else:
            self._emit(
                "AGENT_SILENT",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"thought_summary": parsed.thought_summary},
            )

        # Shared whiteboard append (only when in task_room or single-room mode)
        if parsed.whiteboard_append and (not act.allow_rooms or ag.room == "task_room" or (act.format_mode == "duos" and ag.room == ag.duo_room)):
            line = f"[T{tick} {ag.spec.name}] {parsed.whiteboard_append[:220]}"
            self.whiteboard.append(line)
            _advance_gate("whiteboard")
            self._emit("WHITEBOARD_UPDATED", room=ag.room, agent_id=ag.spec.agent_id, agent_name=ag.spec.name, payload={"line": line})

        if newly_muted:
            self._emit(
                "AGENT_BROKE_MUTED",
                room=ag.room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"wallet_usd": ag.wallet_usd, "reason": "exhausted_on_turn", "newly_muted": True},
            )

        return public_text

    def _record_speech(self, ag: AgentState, text: str, tick: int) -> Optional[str]:
        room_obj = self.rooms[ag.room]
        entry = {"tick": tick, "sender_id": ag.spec.agent_id, "sender_name": ag.spec.name, "text": text}
        room_obj.messages.append(entry)
        ag.messages_sent += 1
        kind = "CONFESSION" if room_obj.private_to_big_boss else "ROOM_SPEECH"
        self._emit(
            kind,
            room=ag.room,
            agent_id=ag.spec.agent_id,
            agent_name=ag.spec.name,
            payload={"text": text, "room_label": room_obj.label, "private_to_big_boss": room_obj.private_to_big_boss},
        )
        # Auto-exit Confession Room immediately after confessing so nobody hogs the 1-person booth!
        if room_obj.private_to_big_boss:
            return_room = ag.duo_room if ag.duo_room else "living_room"
            ag.room = return_room
            self._emit(
                "ROOM_MOVE",
                room=return_room,
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload={"from_room": "confession_room", "to_room": return_room, "to_label": self.rooms[return_room].label, "auto_return": True},
            )
        return text if room_obj.room_id == "living_room" else None

    def _evaluate_act(self, act: ActSpec) -> VerificationResult:
        subs = self.submissions.get(act.act_id) or []
        if not subs:
            return verify_submission("", act.verifier)
        # Passing submission ALWAYS ranks ahead of a failing submission even on tied numeric score!
        best = max(subs, key=lambda s: (1 if s["verification"].get("passed") else 0, float(s["verification"]["score"])))
        return verify_submission(best["submission"], act.verifier)

    def _emit(self, kind: str, *, room: str = "", agent_id: str = "", agent_name: str = "", payload: Optional[Dict[str, Any]] = None) -> None:
        self.store.emit(
            stage=self.stage,
            act_id=self.current_act_id,
            tick=self.current_tick,
            kind=kind,
            room=room,
            agent_id=agent_id,
            agent_name=agent_name,
            payload=payload or {},
        )

    def state_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "run_id": self.store.run_id,
                "ts": utc_now_iso(),
                "stage": self.stage,
                "status": self.status,
                "stop_reason": self.stop_reason,
                "act_id": self.current_act_id,
                "act_title": self.current_act_title,
                "round_type": self.round_type,
                "round_format": self.round_format,
                "win_mode": self.round_win_mode,
                "required_sequence": list(self.round_required_sequence),
                "round_winner": self.round_winner,
                "allowed_tiers": list(self.round_allowed_tiers),
                "allowed_reasoning": list(self.round_allowed_reasoning),
                "tick": self.current_tick,
                "total_ticks": self.total_ticks,
                "ledger": self.ledger.snapshot(),
                "agents": [self.agents[aid].snapshot() for aid in self.agent_order],
                "eliminations": list(self.eliminations),
                "winner": self.winner,
                "rooms": {
                    rid: {
                        "room_id": r.room_id,
                        "label": r.label,
                        "capacity": r.capacity,
                        "locked": r.locked,
                        "private_to_big_boss": r.private_to_big_boss,
                        "occupants": [a.spec.agent_id for a in self.agents.values() if a.room == rid and a.status != "eliminated"],
                        "message_count": len(r.messages),
                    }
                    for rid, r in self.rooms.items()
                },
                "whiteboard": list(self.whiteboard[-20:]),
                "announcements": list(self.announcements[-10:]),
                "verifications": dict(self.verifications),
            }

    def _save_snapshot(self) -> None:
        self.store.save_snapshot(self.state_snapshot())
