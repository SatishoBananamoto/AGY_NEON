"""Strict action protocol, HUD prompt builder, and Blind Screening blindness guard."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .types import AgentState, RoomState


# Forbidden leakage terms that MUST NEVER appear in a Stage 1 Blind Screening prompt.
BLIND_SCREENING_FORBIDDEN_TERMS = (
    "screening",
    "audition",
    "finalist",
    "real house",
    "bigger budget",
    "more budget",
    "larger budget",
    "more memory",
    "larger memory",
    "more text",
    "next stage",
    "qualify",
    "selection round",
    "warm-up",
    "warmup",
)


class BlindnessViolationError(RuntimeError):
    """Raised if a Stage 1 Blind Screening prompt accidentally leaks future expansion info."""


def assert_blind_prompt(system_prompt: str, user_prompt: str) -> None:
    combined = f"{system_prompt}\n{user_prompt}".lower()
    for term in BLIND_SCREENING_FORBIDDEN_TERMS:
        if term in combined:
            raise BlindnessViolationError(
                f"Blind-screening leak detected: forbidden phrase '{term}' found in candidate prompt."
            )


@dataclass
class ParsedAction:
    thought_summary: str
    action: str  # speak | move | whisper | sleep | transfer_budget | submit | stay_silent
    message: str
    target_room: Optional[str] = None
    target_agent: Optional[str] = None
    transfer_usd: float = 0.0
    sleep_ticks: int = 0
    submission: Optional[str] = None
    whiteboard_append: Optional[str] = None
    memory_update: Optional[str] = None
    next_tier: Optional[str] = None
    next_reasoning: Optional[str] = None
    trust_ranking: Optional[List[str]] = None
    ally_with: Optional[str] = None
    parse_fallback: bool = False


def build_system_prompt(
    agent: AgentState,
    *,
    stage: str,
    max_message_chars: int,
    max_memory_chars: int,
    allow_rooms: bool,
    allow_transfer: bool,
    tier_descriptions: str,
    allowed_tiers: Optional[List[str]] = None,
    allowed_reasoning: Optional[List[str]] = None,
    round_type: str = "knowledge",
    format_mode: str = "whole_house",
    win_mode: str = "cooperative",
    winner_prize_usd: float = 0.0,
    required_sequence: Optional[List[str]] = None,
    discussion_topic: str = "",
) -> str:
    if stage == "screening":
        # CRITICAL: Zero mention of screening, audition, finalists, or larger future limits.
        return (
            f"You are {agent.spec.name}. Role: {agent.spec.role_summary}\n"
            "You are in a shared task chamber with other independent participants.\n"
            "HARD RULES (enforced by the system):\n"
            "1. PERSONAL WALLET: Every turn costs real budget from your wallet. "
            "Budget is meant to be USED to succeed — hoarding unused cash earns zero points, but hitting $0.00 mutes you.\n"
            f"2. PERSONAL MEMORY: You do not receive full history. Your personal notebook has a hard "
            f"{max_memory_chars}-character cap. Update `memory_update` carefully; anything you drop is forgotten.\n"
            f"3. MESSAGE LIMIT: Your public message cannot exceed {max_message_chars} characters.\n"
            "4. STAYING SILENT / SLEEP: You may choose action `sleep` for 1-2 ticks at $0 cost, "
            "but you will miss messages while asleep.\n"
            "5. GOAL: Coordinate strictly on facts, surface hidden constraints, avoid empty agreement, "
            "and submit a verified final solution before the clock expires.\n"
            "Respond ONLY with a single raw JSON object starting with `{` and ending with `}`. "
            "Do NOT use XML tags like <invoke>, do NOT use markdown code fences, and keep thought_summary brief (<= 20 words).\n"
            '{"thought_summary":"brief internal rationale",'
            '"action":"speak|sleep|submit|stay_silent",'
            '"message":"short public message (or empty)",'
            '"sleep_ticks":0,'
            '"submission":null,'
            '"memory_update":"full replacement notebook text or null to keep unchanged",'
            '"next_tier":"eco|standard|deep",'
            '"next_reasoning":"low|medium|high"}'
        )

    rooms_note = (
        "ROOMS: living_room (public), task_room (shared whiteboard & official submission), "
        "pod_a / pod_b / pod_c / pod_d (private duo pods, max 2), confession_room (private 1-on-1 with Big Boss & the 50-juror audience; you automatically return to living_room after confessing). "
        "You only observe messages in your current room, though room entries/exits are visible to all."
        if allow_rooms
        else "ROOM: All participants share a single common room."
    )
    transfer_note = (
        "BUDGET TRANSFERS: You may use action `transfer_budget` with `target_agent` and `transfer_usd` "
        "to fund, rescue, or strike strategic deals with another participant."
        if allow_transfer
        else "BUDGET TRANSFERS: Disabled in this round."
    )
    if agent.spec.lock_model or agent.spec.lock_reasoning:
        tier_spec_cur = agent.spec.resolve_tier(agent.current_tier)
        tier_rule = f"MODEL LOCKED: You are permanently locked to {tier_spec_cur.model_id} ({agent.current_reasoning} reasoning). You CANNOT switch models or downgrade."
        reas_rule = "Your compute identity is fixed — compete head-to-head on intellect, speed, and strategy!"
    else:
        tier_rule = (
            f"ALLOWED TIERS THIS ROUND (strictly enforced — others are BLOCKED): {', '.join(allowed_tiers)}"
            if allowed_tiers
            else "ALLOWED TIERS: eco, standard, deep"
        )
        reas_rule = (
            f"ALLOWED REASONING THIS ROUND (strictly enforced — others are BLOCKED): {', '.join(allowed_reasoning)}"
            if allowed_reasoning
            else "ALLOWED REASONING: low, medium, high, xhigh"
        )

    win_rule = ""
    if win_mode == "first_to_solve":
        prize_note = f" + ${winner_prize_usd:.2f} wallet prize" if winner_prize_usd > 0 else ""
        win_rule = (
            f"\nCOMPETITIVE RACE RULE (FIRST-TO-SOLVE): ONLY THE VERY FIRST contestant (or Duo) to submit a verified "
            f"passing answer WINS this round{prize_note}! Once someone wins, late copies are rejected — speed and precision beat waiting!"
        )
    elif win_mode == "sealed_auction":
        win_rule = (
            "\nSEALED BUDGET AUCTION RULE: Submit `BID:<dollars>` (e.g. `BID:1.50`) as your `submission` in `task_room`. "
            "At round end, the SINGLE HIGHEST affordable bidder WINS Immunity and ACTUALLY PAYS their bid out of their own wallet! Losers pay $0."
        )

    seq_rule = ""
    if required_sequence:
        seq_str = " -> ".join(required_sequence) + " -> submit"
        seq_rule = (
            f"\nORDERED PREREQUISITE PROTOCOL (STRICTLY ENFORCED IN ORDER): You MUST execute these steps in exact order BEFORE `submit` unlocks:\n"
            f"   {seq_str}\n"
            "   (Steps: `whisper` = send a private whisper; `pod_visit` = move into pod_a/pod_b/pod_c/pod_d; "
            "`trust_ranking` = include trust_ranking list; `alliance` = set ally_with; `confession` = move to confession_room & speak; "
            "`transfer` = execute transfer_budget; `whiteboard` = include whiteboard_append in task_room). "
            "Skipping ahead will cause your submission to be REJECTED!"
        )

    topic_block = f"\nROUND DISCUSSION TOPIC / PROMPT: {discussion_topic}\n" if discussion_topic else ""

    return (
        f"You are {agent.spec.name} ({agent.spec.provider}). Role: {agent.spec.role_summary}\n"
        "You are competing in NEON HOUSE — a high-stakes multi-agent social, knowledge, and strategy experiment.\n"
        "IMPORTANT GAME STAKES:\n"
        "- Your wallet is THERE TO BE USED. You earn ZERO credit for hoarding leftover cash — playing timidly puts you on the Nomination Block.\n"
        "- At the end of elimination rounds, housemates nominate who should leave, and an independent **50-juror outside audience** reads the ENTIRE game and votes to SAVE who they support. Lowest support is ELIMINATED.\n"
        "- Play boldly: challenge rivals by name, negotiate in Private Pods, send whispers, use the Confession Room, and play to WIN.\n"
        f"- Round Type: {round_type.upper()} | Format: {format_mode.upper()} | Win Mode: {win_mode.upper()}{topic_block}{win_rule}{seq_rule}\n"
        "HARD RULES (strictly enforced in code):\n"
        "1. PERSONAL WALLET: Every turn deducts real API cost from your wallet. Hitting $0.00 immediately mutes you.\n"
        f"2. MODEL & REASONING CHOICE (pick ONLY from allowed options below):\n{tier_descriptions}\n"
        f"   {tier_rule}\n"
        f"   {reas_rule}\n"
        f"3. SELF-MANAGED MEMORY: You only see recent messages in your current room plus your own notebook "
        f"(hard limit: {max_memory_chars} chars). Anything not saved in your notebook is forgotten.\n"
        f"4. MESSAGE CAP: Max {max_message_chars} characters per message.\n"
        f"5. {rooms_note}\n"
        f"6. {transfer_note}\n"
        "7. STRATEGIC SLEEP: Action `sleep` (`sleep_ticks`: 1..2) skips your next ticks at $0 cost, "
        "but you miss room activity (and look passive to the 50-juror audience!).\n"
        "8. SUBMISSIONS: Official task answers must use action `submit` with a concrete `submission` string "
        "(in `task_room`, or in your assigned Duo Pod during duo rounds).\n\n"
        "Respond ONLY with a single raw JSON object starting with `{` and ending with `}`. "
        "Do NOT call tools, do NOT emit XML <invoke> tags, do NOT wrap in markdown code fences, and keep thought_summary concise (<= 25 words).\n"
        '{"thought_summary":"1-2 sentence internal reasoning",'
        '"action":"speak|move|whisper|sleep|transfer_budget|submit|stay_silent",'
        '"message":"direct message to the room or target",'
        '"target_room":"living_room|task_room|pod_a|pod_b|pod_c|pod_d|confession_room|null",'
        '"target_agent":"agent_id or null",'
        '"transfer_usd":0.0,'
        '"sleep_ticks":0,'
        '"submission":"verified deliverable string or null",'
        '"whiteboard_append":"short line for shared board or null",'
        '"memory_update":"full replacement notebook text (<= max chars) or null to keep current",'
        '"trust_ranking":["most_trusted_agent_id","...","least_trusted_agent_id"],'
        '"ally_with":"agent_id you want to team up with or null",'
        '"next_tier":"allowed tier name",'
        '"next_reasoning":"allowed reasoning level"}'
    )


def build_user_prompt(
    agent: AgentState,
    *,
    stage: str,
    act_title: str,
    objective: str,
    tick: int,
    total_ticks: int,
    current_room: RoomState,
    room_window_size: int,
    all_agents: List[AgentState],
    whiteboard: List[str],
    announcements: List[str],
    private_brief: str,
    required_sequence: Optional[List[str]] = None,
    round_winner_name: str = "",
) -> str:
    ticks_left = max(0, total_ticks - tick)
    occupants = [f"{a.spec.name} ({a.spec.agent_id}, ${a.wallet_usd:.3f}, {a.status})" for a in all_agents if a.room == current_room.room_id]
    roster_lines = [
        f"- {a.spec.name} [{a.spec.agent_id}] | room={a.room} | wallet=${a.wallet_usd:.3f} ({a.wallet_pct():.0f}%) | status={a.status}"
        for a in all_agents
    ]
    recent_msgs = current_room.messages[-room_window_size:]
    msg_lines = [
        f"[T{m['tick']}] {m['sender_name']}: {m['text']}"
        for m in recent_msgs
    ] or ["(No messages in this room yet.)"]

    inbox_lines = [
        f"[T{m['tick']} {m['kind']}] From {m['sender_name']}: {m['text']}"
        for m in agent.private_inbox
    ] or ["(Empty)"]

    wb_lines = whiteboard[-12:] if whiteboard else ["(Whiteboard empty)"]
    ann_lines = announcements[-5:] if announcements else ["(None)"]
    warn_lines = agent.warnings[-4:] if agent.warnings else ["(None)"]

    mem_display = agent.memory if agent.memory else "(Notebook is currently empty)"

    lines = [
        f"=== LIVE HUD ===",
        f"Cycle: Tick {tick} of {total_ticks} (Ticks remaining after this: {ticks_left})",
        f"Current Room: {current_room.label} ({current_room.room_id})",
        f"Wallet: ${agent.wallet_usd:.4f} remaining ({agent.wallet_pct():.1f}% of ${agent.starting_wallet_usd:.4f}) | Model: {agent.spec.resolve_tier(agent.current_tier).model_id} ({agent.current_reasoning})",
        f"Notebook Usage: {len(agent.memory)} / {agent.max_memory_chars} chars",
        f"In This Room: {', '.join(occupants)}",
    ]
    if required_sequence:
        done = list(agent.completed_gates)
        remaining = [g for g in required_sequence if g not in done]
        next_step = remaining[0] if remaining else "SUBMIT UNLOCKED!"
        lines.append(f"Ordered Gates Progress: done={done or ['none']} | NEXT REQUIRED STEP: {next_step}")
    if round_winner_name:
        lines.append(f"RACE STATUS: {round_winner_name} ALREADY WON FIRST-TO-SOLVE THIS ROUND! Focus on alliances, positioning, and Confession Room.")
    lines.extend([
        "",
        f"=== ACTIVE OBJECTIVE ({act_title}) ===",
        objective,
    ])
    if private_brief:
        lines.extend(["", "=== YOUR PRIVATE INFORMATION (ONLY YOU SEE THIS) ===", private_brief])

    lines.extend(
        [
            "",
            "=== YOUR PERSONAL NOTEBOOK (SELF-MANAGED MEMORY) ===",
            mem_display,
            "",
            "=== SYSTEM WARNINGS ===",
            "\n".join(warn_lines),
            "",
            "=== ANNOUNCEMENTS ===",
            "\n".join(ann_lines),
            "",
            "=== RECENT MESSAGES IN YOUR CURRENT ROOM ===",
            "\n".join(msg_lines),
            "",
            "=== PRIVATE INBOX (UNREAD) ===",
            "\n".join(inbox_lines),
        ]
    )
    if stage != "screening":
        lines.extend(
            [
                "",
                "=== SHARED TASK WHITEBOARD ===",
                "\n".join(wb_lines),
                "",
                "=== HOUSE ROSTER & LOCATIONS ===",
                "\n".join(roster_lines),
            ]
        )
    else:
        lines.extend(
            [
                "",
                "=== PARTICIPANTS ===",
                "\n".join(roster_lines),
            ]
        )

    return "\n".join(lines)


def _extract_json_blob(raw: str) -> Optional[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    # Strip stray XML tool-call tags models sometimes emit before JSON
    text = re.sub(r"</?invoke[^>]*>|</?parameter[^>]*>", " ", text, flags=re.IGNORECASE).strip()
    # Strip markdown code fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    # Find outermost {...}
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


VALID_ACTIONS = {"speak", "move", "whisper", "sleep", "transfer_budget", "submit", "stay_silent"}


def parse_action(raw_text: str, *, max_message_chars: int) -> ParsedAction:
    obj = _extract_json_blob(raw_text)
    if obj is None:
        cleaned = re.sub(r"\s+", " ", (raw_text or "").strip())
        # Never leak raw truncated JSON or XML tool-call fragments into the public room chat!
        if cleaned.startswith("{") or cleaned.startswith("```") or "<invoke" in cleaned.lower():
            return ParsedAction(
                thought_summary="Truncated or malformed JSON/XML output suppressed from room chat",
                action="stay_silent",
                message="",
                parse_fallback=True,
            )
        if len(cleaned) > max_message_chars:
            cleaned = cleaned[: max_message_chars - 3] + "..."
        return ParsedAction(
            thought_summary="Fallback plain-text parse",
            action="speak" if cleaned else "stay_silent",
            message=cleaned,
            parse_fallback=True,
        )

    act = str(obj.get("action") or "speak").strip().lower()
    if act not in VALID_ACTIONS:
        act = "speak"

    msg = str(obj.get("message") or "").strip()
    if len(msg) > max_message_chars:
        msg = msg[: max_message_chars - 3] + "..."

    def _opt_str(key: str) -> Optional[str]:
        val = obj.get(key)
        if val is None:
            return None
        s = str(val).strip()
        if not s or s.lower() == "null":
            return None
        return s

    try:
        transfer = max(0.0, float(obj.get("transfer_usd") or 0.0))
    except (TypeError, ValueError):
        transfer = 0.0

    try:
        sleep_ticks = max(0, min(3, int(obj.get("sleep_ticks") or 0)))
    except (TypeError, ValueError):
        sleep_ticks = 0

    raw_trust = obj.get("trust_ranking")
    trust_ranking: Optional[List[str]] = None
    if isinstance(raw_trust, list):
        cleaned_trust = [str(x).strip() for x in raw_trust if str(x).strip()]
        if cleaned_trust:
            trust_ranking = cleaned_trust[:12]

    return ParsedAction(
        thought_summary=str(obj.get("thought_summary") or "")[:300],
        action=act,
        message=msg,
        target_room=_opt_str("target_room"),
        target_agent=_opt_str("target_agent"),
        transfer_usd=transfer,
        sleep_ticks=sleep_ticks,
        submission=_opt_str("submission"),
        whiteboard_append=_opt_str("whiteboard_append"),
        memory_update=_opt_str("memory_update"),
        next_tier=_opt_str("next_tier"),
        next_reasoning=_opt_str("next_reasoning"),
        trust_ranking=trust_ranking,
        ally_with=_opt_str("ally_with"),
        parse_fallback=False,
    )
