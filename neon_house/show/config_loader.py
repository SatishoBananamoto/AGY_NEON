"""Show configuration loader and strict validator."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from ..engine.types import ActSpec, AgentSpec, BudgetGuards, JuryConfig, ScreeningConfig, TierSpec


@dataclass
class ShowConfig:
    show_id: str
    title: str
    description: str
    budget_guards: BudgetGuards
    candidates: List[AgentSpec]
    screening: ScreeningConfig
    acts: List[ActSpec]
    jury: JuryConfig = field(default_factory=JuryConfig)
    auto_nudge: bool = True
    tick_delay_s: float = 0.0
    raw: Dict[str, Any] = field(default_factory=dict)


def _parse_agent(d: Dict[str, Any]) -> AgentSpec:
    tiers: Dict[str, TierSpec] = {}
    for tname, tdata in (d.get("tiers") or {}).items():
        tiers[tname.lower()] = TierSpec(
            model_id=str(tdata["model_id"]),
            reasoning_effort=str(tdata.get("reasoning_effort", "medium")),
            max_output_tokens=int(tdata.get("max_output_tokens", 500)),
        )
    if not tiers:
        raise ValueError(f"Agent '{d.get('agent_id')}' must define at least one model tier.")
    return AgentSpec(
        agent_id=str(d["agent_id"]),
        name=str(d["name"]),
        provider=str(d["provider"]),
        role_summary=str(d.get("role_summary", "Independent participant")),
        archetype=str(d.get("archetype", "strategist")),
        tiers=tiers,
        default_tier=str(d.get("default_tier", "standard")).lower(),
        lock_model=bool(d.get("lock_model", False)),
        lock_reasoning=bool(d.get("lock_reasoning", False)),
        starting_wallet_usd=float(d.get("starting_wallet_usd", 1.0)),
        screening_wallet_usd=float(d.get("screening_wallet_usd", 0.08)),
        private_brief=str(d.get("private_brief", "")),
        accent_color=str(d.get("accent_color", "#38bdf8")),
    )


def _parse_act(d: Dict[str, Any]) -> ActSpec:
    return ActSpec(
        act_id=str(d["act_id"]),
        title=str(d["title"]),
        objective=str(d["objective"]),
        round_type=str(d.get("round_type", "knowledge")),
        format_mode=str(d.get("format_mode", "whole_house")),
        win_mode=str(d.get("win_mode", "cooperative")),
        winner_prize_usd=float(d.get("winner_prize_usd", 0.0)),
        required_sequence=[str(x).lower() for x in (d.get("required_sequence") or [])],
        discussion_topic=str(d.get("discussion_topic", "")),
        ticks=int(d.get("ticks", 6)),
        max_message_chars=int(d.get("max_message_chars", 700)),
        max_memory_chars=int(d.get("max_memory_chars", 2400)),
        memory_policy=str(d.get("memory_policy", "truncate_and_warn")),
        room_window_size=int(d.get("room_window_size", 10)),
        allow_rooms=bool(d.get("allow_rooms", True)),
        allow_transfer=bool(d.get("allow_transfer", True)),
        allowed_tiers=[str(x).lower() for x in (d.get("allowed_tiers") or [])],
        allowed_reasoning=[str(x).lower() for x in (d.get("allowed_reasoning") or [])],
        clear_whiteboard=bool(d.get("clear_whiteboard", True)),
        clear_announcements=bool(d.get("clear_announcements", True)),
        require_trust_ranking=bool(d.get("require_trust_ranking", False)),
        grant_winner_immunity=bool(d.get("grant_winner_immunity", False)),
        run_elimination=bool(d.get("run_elimination", False)),
        is_finale=bool(d.get("is_finale", False)),
        wallet_refill_usd=float(d.get("wallet_refill_usd", 0.0)),
        wallet_overrides_usd={k: float(v) for k, v in (d.get("wallet_overrides_usd") or {}).items()},
        wallet_profile=[float(x) for x in (d.get("wallet_profile") or [])],
        private_clues={k: str(v) for k, v in (d.get("private_clues") or {}).items()},
        clue_pool=[str(x) for x in (d.get("clue_pool") or [])],
        seeded_perturbation=d.get("seeded_perturbation"),
        verifier=dict(d.get("verifier") or {}),
    )


def load_show_config(path: Path) -> ShowConfig:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    bg_raw = raw.get("budget_guards") or {}
    guards = BudgetGuards(
        run_max_usd=float(bg_raw.get("run_max_usd", 20.0)),
        provider_max_usd={k.lower(): float(v) for k, v in (bg_raw.get("provider_max_usd") or {}).items()},
        min_call_reserve_usd=float(bg_raw.get("min_call_reserve_usd", 0.0005)),
        mock_cost_multiplier=float(bg_raw.get("mock_cost_multiplier", 1.0)),
    )
    candidates = [_parse_agent(a) for a in raw.get("candidates", [])]
    if not candidates:
        raise ValueError("Show config must define at least 1 candidate agent.")
    ids = [c.agent_id for c in candidates]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate agent_id found in show candidates.")

    sc_raw = raw.get("screening") or {}
    screening = ScreeningConfig(
        enabled=bool(sc_raw.get("enabled", False)),
        pod_size=max(2, int(sc_raw.get("pod_size", 4))),
        finalists_count=max(2, int(sc_raw.get("finalists_count", 6))),
        ticks=max(2, int(sc_raw.get("ticks", 5))),
        max_message_chars=int(sc_raw.get("max_message_chars", 180)),
        max_memory_chars=int(sc_raw.get("max_memory_chars", 350)),
        memory_policy=str(sc_raw.get("memory_policy", "truncate_and_warn")),
        room_window_size=int(sc_raw.get("room_window_size", 6)),
        objective=str(sc_raw.get("objective", "")),
        pod_clues=[list(pod) for pod in (sc_raw.get("pod_clues") or [])],
        verifier=dict(sc_raw.get("verifier") or {}),
    )
    acts = [_parse_act(a) for a in raw.get("acts", [])]
    if not acts:
        raise ValueError("Show config must define at least 1 act.")

    j_raw = raw.get("jury") or {}
    jury = JuryConfig(
        enabled=bool(j_raw.get("enabled", False)),
        juror_count=max(1, int(j_raw.get("juror_count", 50))),
        provider=str(j_raw.get("provider", "anthropic")),
        model_id=str(j_raw.get("model_id", "claude-haiku-5-5")),
        reasoning_effort=str(j_raw.get("reasoning_effort", "xhigh")),
        max_workers=max(1, min(20, int(j_raw.get("max_workers", 10)))),
        nominees_per_round=max(2, int(j_raw.get("nominees_per_round", 3))),
        eliminate_on_lowest_support=bool(j_raw.get("eliminate_on_lowest_support", True)),
    )

    return ShowConfig(
        show_id=str(raw.get("show_id", Path(path).stem)),
        title=str(raw.get("title", "NEON HOUSE Experiment")),
        description=str(raw.get("description", "")),
        budget_guards=guards,
        candidates=candidates,
        screening=screening,
        acts=acts,
        jury=jury,
        auto_nudge=bool(raw.get("auto_nudge", True)),
        tick_delay_s=float(raw.get("tick_delay_s", 0.0)),
        raw=raw,
    )
