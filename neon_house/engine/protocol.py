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
) -> str:
    if stage == "screening":
        # CRITICAL: Zero mention of screening, audition, finalists, or larger future limits.
        return (
            f"You are {agent.spec.name}. Role: {agent.spec.role_summary}\n"
            "You are in a shared task chamber with other independent participants.\n"
            "HARD RULES (enforced by the system):\n"
            f"1. PERSONAL WALLET: Every turn you take costs real budget from your wallet. "
            "If your wallet hits $0.00, you are immediately muted.\n"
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
        "pod_a (private, max 2), pod_b (private, max 2), confession_room (private 1-on-1 with Big Boss). "
        "You only observe messages in your current room, though room entries/exits are visible to all."
        if allow_rooms
        else "ROOM: All participants share a single common room."
    )
    transfer_note = (
        "BUDGET TRANSFERS: You may use action `transfer_budget` with `target_agent` and `transfer_usd` "
        "to fund or rescue another participant (or negotiate deals)."
        if allow_transfer
        else "BUDGET TRANSFERS: Disabled in this act."
    )
    return (
        f"You are {agent.spec.name} ({agent.spec.provider}). Role: {agent.spec.role_summary}\n"
        "You are participating in NEON HOUSE, a live multi-agent coordination experiment run by Big Boss.\n"
        "Do NOT perform fake drama. Act genuinely to solve the objective task, protect your survival and budget, "
        "verify claims rigorously, and adapt to real constraints.\n\n"
        "HARD RULES (strictly enforced in code):\n"
        "1. PERSONAL WALLET: Every turn deducts real API cost from your wallet. Hitting $0.00 immediately mutes you.\n"
        f"2. MODEL & REASONING CHOICE: You choose your next turn's tier and reasoning effort:\n{tier_descriptions}\n"
        "   Higher tiers and higher reasoning cost significantly more from your own wallet.\n"
        f"3. SELF-MANAGED MEMORY: You only see recent messages in your current room plus your own notebook "
        f"(hard limit: {max_memory_chars} chars). Anything not saved in your notebook is forgotten.\n"
        f"4. MESSAGE CAP: Max {max_message_chars} characters per message.\n"
        f"5. {rooms_note}\n"
        f"6. {transfer_note}\n"
        "7. STRATEGIC SLEEP: Action `sleep` (`sleep_ticks`: 1..3) skips your next ticks at $0 cost, "
        "but you miss room activity while asleep.\n"
        "8. SUBMISSIONS: Official answers must be submitted with action `submit` and a concrete `submission` string "
        "(in `task_room` when rooms are enabled).\n\n"
        "Respond ONLY with a single raw JSON object starting with `{` and ending with `}`. "
        "Do NOT call tools, do NOT emit XML <invoke> tags, do NOT wrap in markdown code fences, and keep thought_summary concise (<= 25 words).\n"
        '{"thought_summary":"1-2 sentence internal reasoning",'
        '"action":"speak|move|whisper|sleep|transfer_budget|submit|stay_silent",'
        '"message":"message text or empty",'
        '"target_room":"living_room|task_room|pod_a|pod_b|confession_room|null",'
        '"target_agent":"agent_id or null",'
        '"transfer_usd":0.0,'
        '"sleep_ticks":0,'
        '"submission":"verified deliverable string or null",'
        '"whiteboard_append":"short line to append to task_room whiteboard or null",'
        '"memory_update":"full replacement notebook text (<= max chars) or null to keep current",'
        '"next_tier":"eco|standard|deep",'
        '"next_reasoning":"low|medium|high"}'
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
        f"Wallet: ${agent.wallet_usd:.4f} remaining ({agent.wallet_pct():.1f}% of ${agent.starting_wallet_usd:.4f}) | Tier: {agent.current_tier} ({agent.current_reasoning})",
        f"Notebook Usage: {len(agent.memory)} / {agent.max_memory_chars} chars",
        f"In This Room: {', '.join(occupants)}",
        "",
        f"=== ACTIVE OBJECTIVE ({act_title}) ===",
        objective,
    ]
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
        parse_fallback=False,
    )
