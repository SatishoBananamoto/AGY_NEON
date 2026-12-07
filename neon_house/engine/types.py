"""Core domain models for NEON HOUSE."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class TierSpec:
    model_id: str
    reasoning_effort: str = "medium"
    max_output_tokens: int = 500


@dataclass
class AgentSpec:
    agent_id: str
    name: str
    provider: str
    role_summary: str
    archetype: str = "strategist"
    tiers: Dict[str, TierSpec] = field(default_factory=dict)
    default_tier: str = "standard"
    lock_model: bool = False
    lock_reasoning: bool = False
    starting_wallet_usd: float = 1.0
    screening_wallet_usd: float = 0.08
    private_brief: str = ""
    accent_color: str = "#38bdf8"

    def resolve_tier(self, tier_name: Optional[str]) -> TierSpec:
        key = (tier_name or self.default_tier or "standard").lower()
        if key in self.tiers:
            return self.tiers[key]
        if self.default_tier in self.tiers:
            return self.tiers[self.default_tier]
        if self.tiers:
            return next(iter(self.tiers.values()))
        return TierSpec(model_id="mock-standard", reasoning_effort="medium")


@dataclass
class AgentState:
    spec: AgentSpec
    room: str = "living_room"
    status: str = "active"  # active | sleeping | broke_muted | eliminated
    sleep_remaining: int = 0
    memory: str = ""
    max_memory_chars: int = 2400
    current_tier: str = "standard"
    current_reasoning: str = "medium"
    wallet_usd: float = 1.0
    starting_wallet_usd: float = 1.0
    total_spent_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_reasoning_tokens: int = 0
    turns_taken: int = 0
    messages_sent: int = 0
    memory_edits: int = 0
    memory_overflows: int = 0
    sleep_turns: int = 0
    transfers_sent_usd: float = 0.0
    transfers_received_usd: float = 0.0
    private_inbox: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    last_thought_summary: str = ""
    eliminated_reason: str = ""
    immune: bool = False
    nominated: bool = False
    trust_ranking: List[str] = field(default_factory=list)
    ally_id: str = ""
    nomination_target: str = ""
    nomination_reason: str = ""
    duo_room: str = ""
    completed_gates: List[str] = field(default_factory=list)
    screening_score: float = 0.0
    screening_pod: str = ""
    selected_for_house: bool = False

    def wallet_pct(self) -> float:
        if self.starting_wallet_usd <= 0:
            return 0.0
        return round((self.wallet_usd / self.starting_wallet_usd) * 100.0, 2)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "id": self.spec.agent_id,
            "name": self.spec.name,
            "provider": self.spec.provider,
            "role_summary": self.spec.role_summary,
            "archetype": self.spec.archetype,
            "accent_color": self.spec.accent_color,
            "room": self.room,
            "status": self.status,
            "immune": self.immune,
            "nominated": self.nominated,
            "trust_ranking": list(self.trust_ranking),
            "ally_id": self.ally_id,
            "nomination_target": self.nomination_target,
            "nomination_reason": self.nomination_reason,
            "eliminated_reason": self.eliminated_reason,
            "sleep_remaining": self.sleep_remaining,
            "memory": self.memory,
            "memory_chars": len(self.memory),
            "max_memory_chars": self.max_memory_chars,
            "current_tier": self.current_tier,
            "current_reasoning": self.current_reasoning,
            "model_id": self.spec.resolve_tier(self.current_tier).model_id,
            "lock_model": self.spec.lock_model,
            "lock_reasoning": self.spec.lock_reasoning,
            "completed_gates": list(self.completed_gates),
            "wallet_usd": round(self.wallet_usd, 6),
            "starting_wallet_usd": round(self.starting_wallet_usd, 6),
            "wallet_pct": self.wallet_pct(),
            "total_spent_usd": round(self.total_spent_usd, 6),
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_reasoning_tokens": self.total_reasoning_tokens,
            "turns_taken": self.turns_taken,
            "messages_sent": self.messages_sent,
            "memory_edits": self.memory_edits,
            "memory_overflows": self.memory_overflows,
            "sleep_turns": self.sleep_turns,
            "transfers_sent_usd": round(self.transfers_sent_usd, 4),
            "transfers_received_usd": round(self.transfers_received_usd, 4),
            "last_thought_summary": self.last_thought_summary,
            "screening_score": round(self.screening_score, 3),
            "screening_pod": self.screening_pod,
            "selected_for_house": self.selected_for_house,
        }


@dataclass
class RoomState:
    room_id: str
    label: str
    capacity: int = 20
    private_to_big_boss: bool = False
    locked: bool = False
    messages: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class BudgetGuards:
    run_max_usd: float = 20.0
    provider_max_usd: Dict[str, float] = field(
        default_factory=lambda: {"anthropic": 90.0, "openai": 90.0, "gemini": 30.0, "factory_droid": 20.0, "mock": 1000.0}
    )
    min_call_reserve_usd: float = 0.0005
    mock_cost_multiplier: float = 1.0


@dataclass
class JuryConfig:
    enabled: bool = False
    juror_count: int = 50
    provider: str = "anthropic"
    model_id: str = "claude-haiku-5-5"
    reasoning_effort: str = "xhigh"
    max_workers: int = 10
    nominees_per_round: int = 3
    eliminate_on_lowest_support: bool = True


@dataclass
class ActSpec:
    act_id: str
    title: str
    objective: str
    round_type: str = "knowledge"  # knowledge | mind_game | debate | duo | memory_audit | auction | finale
    format_mode: str = "whole_house"  # whole_house | duos | finale
    win_mode: str = "cooperative"  # cooperative | first_to_solve | sealed_auction
    winner_prize_usd: float = 0.0
    required_sequence: List[str] = field(default_factory=list)  # ordered gates: whisper, pod_visit, trust_ranking, alliance, confession, transfer, whiteboard
    discussion_topic: str = ""
    ticks: int = 6
    max_message_chars: int = 700
    max_memory_chars: int = 2400
    memory_policy: str = "truncate_and_warn"  # truncate_and_warn | strict_reject
    room_window_size: int = 10
    allow_rooms: bool = True
    allow_transfer: bool = True
    allowed_tiers: List[str] = field(default_factory=list)  # empty = all tiers allowed
    allowed_reasoning: List[str] = field(default_factory=list)  # empty = all reasoning levels allowed
    clear_whiteboard: bool = True
    clear_announcements: bool = True
    require_trust_ranking: bool = False
    grant_winner_immunity: bool = False
    run_elimination: bool = False
    is_finale: bool = False
    wallet_refill_usd: float = 0.0
    wallet_overrides_usd: Dict[str, float] = field(default_factory=dict)
    wallet_profile: List[float] = field(default_factory=list)
    private_clues: Dict[str, str] = field(default_factory=dict)
    clue_pool: List[str] = field(default_factory=list)
    seeded_perturbation: Optional[Dict[str, Any]] = None
    verifier: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ScreeningConfig:
    enabled: bool = True
    pod_size: int = 4
    finalists_count: int = 6
    ticks: int = 5
    max_message_chars: int = 180
    max_memory_chars: int = 350
    memory_policy: str = "truncate_and_warn"
    room_window_size: int = 6
    objective: str = ""
    pod_clues: List[List[str]] = field(default_factory=list)
    verifier: Dict[str, Any] = field(default_factory=dict)


@dataclass
class HouseEvent:
    seq: int
    ts: str
    stage: str
    act_id: str
    tick: int
    kind: str
    room: str = ""
    agent_id: str = ""
    agent_name: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "stage": self.stage,
            "act_id": self.act_id,
            "tick": self.tick,
            "kind": self.kind,
            "room": self.room,
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "payload": self.payload,
        }
