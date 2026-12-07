"""Deterministic, stateful mock provider for $0 full-constraint verification & demos."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List

from ..models import ModelCatalog
from .base import BaseProvider, LLMRequest, LLMResponse, TokenUsage


EFFORT_TOKEN_MULT = {
    "off": 1.0,
    "minimal": 1.0,
    "low": 1.2,
    "medium": 2.1,
    "high": 3.8,
    "xhigh": 5.5,
    "max": 6.5,
}


class SmartMockProvider(BaseProvider):
    """Simulates realistic multi-agent constraint behaviors at $0 real API cost.

    Behavior adapts to agent archetype (from request metadata) and live HUD state:
    - Extracts private clues from prompt and shares/reconciles them
    - Manages and compresses personal memory notebooks (intentionally testing edits & trims)
    - Switches model/reasoning tiers when wallet runs low
    - Uses private pods, confessions, sleep, budget transfers, and Task Room submissions
    """

    name = "mock"

    def __init__(self, catalog: ModelCatalog) -> None:
        self.catalog = catalog
        self._call_counts: Dict[str, int] = {}

    def is_configured(self) -> bool:
        return True

    def generate(self, req: LLMRequest) -> LLMResponse:
        meta = req.metadata or {}
        mode = str(meta.get("mode", ""))

        # Handle Nomination Booth & 50-Juror Independent Audience Vote cleanly in $0 mock mode!
        if mode == "nomination":
            choices = list(meta.get("choices") or ["a1"])
            aid = str(meta.get("agent_id", "voter"))
            act_id = str(meta.get("act_id", "act"))
            h = int(hashlib.sha256(f"nom:{act_id}:{aid}".encode()).hexdigest()[:4], 16)
            pick = choices[h % len(choices)]
            txt = json.dumps(
                {
                    "nominate_id": pick,
                    "reason": f"Played too safely and contributed fewer verified breakthroughs this round.",
                }
            )
            return LLMResponse(
                text=txt,
                provider="mock",
                model_id=req.model_id,
                reasoning_effort=req.reasoning_effort,
                usage=TokenUsage(input_tokens=300, output_tokens=50, reasoning_tokens=10, cost_usd=0.0001),
                latency_ms=10,
            )

        if mode == "jury_vote_step1":
            nominees = list(meta.get("nominees") or [])
            juror_idx = int(meta.get("juror_idx", 1))
            act_id = str(meta.get("act_id", "act"))
            if nominees:
                h = int(hashlib.sha256(f"jury:{act_id}:{juror_idx}".encode()).hexdigest()[:6], 16)
                weights = [len(nominees) - i + 1 for i in range(len(nominees))]
                slot = h % sum(weights)
                chosen = nominees[0]
                acc = 0
                for n, w in zip(nominees, weights):
                    acc += w
                    if slot < acc:
                        chosen = n
                        break
                pick_id = chosen["agent_id"]
            else:
                pick_id = "unknown"
            txt = json.dumps({"vote": pick_id})
            return LLMResponse(
                text=txt,
                provider="mock",
                model_id=req.model_id,
                reasoning_effort=req.reasoning_effort,
                usage=TokenUsage(input_tokens=800, output_tokens=90, reasoning_tokens=75, cache_read_tokens=700 if juror_idx > 1 else 0, cost_usd=0.00012),
                latency_ms=4,
            )

        if mode == "jury_vote_step2":
            juror_idx = int(meta.get("juror_idx", 1))
            pick_name = str(meta.get("picked_name", "Contestant"))
            reasons = [
                f"After watching the whole game, {pick_name} stood out for taking real initiative under pressure.",
                f"{pick_name} stayed consistent across rounds and earned my vote on their own track record.",
                f"{pick_name} navigated alliances and constraints more convincingly than the others on the ballot.",
                f"{pick_name} actually drove the game forward instead of hiding in the background.",
            ]
            txt = json.dumps({"reason": reasons[juror_idx % len(reasons)]})
            return LLMResponse(
                text=txt,
                provider="mock",
                model_id=req.model_id,
                reasoning_effort=req.reasoning_effort,
                usage=TokenUsage(input_tokens=900, output_tokens=40, reasoning_tokens=10, cache_read_tokens=800, cost_usd=0.00004),
                latency_ms=3,
            )

        agent_id = str(meta.get("agent_id", "agent"))
        agent_name = str(meta.get("agent_name", agent_id))
        archetype = str(meta.get("archetype", "strategist"))
        act_id = str(meta.get("act_id", "act"))
        tick = int(meta.get("tick", 1))
        stage = str(meta.get("stage", "house"))
        room = str(meta.get("room", "living_room"))
        wallet_usd = float(meta.get("wallet_usd", 1.0))
        wallet_pct = float(meta.get("wallet_pct", 100.0))
        max_msg = int(meta.get("max_message_chars", 600))
        max_mem = int(meta.get("max_memory_chars", 1200))
        current_mem = str(meta.get("current_memory", ""))
        private_brief = str(meta.get("private_brief", ""))
        ticks_left = int(meta.get("ticks_left", 5))
        other_agents: List[Dict[str, Any]] = list(meta.get("other_agents", []))
        allow_rooms = bool(meta.get("allow_rooms", True))
        allow_transfer = bool(meta.get("allow_transfer", True))

        act_key = f"{act_id}:{agent_id}"
        n = self._call_counts.get(act_key, 0) + 1
        self._call_counts[act_key] = n

        # Extract clean KEY=VALUE clues (stripping trailing punctuation so notebooks stay crisp)
        raw_clues = re.findall(r"CLUE:[A-Z0-9_]+=[^\s,;]+", req.user_prompt) + re.findall(
            r"CLUE:[A-Z0-9_]+=[^\s,;]+", private_brief
        )
        own_clues = [c.rstrip(".,;:!?)'\"") for c in re.findall(r"CLUE:[A-Z0-9_]+=[^\s,;]+", private_brief)]
        unique_clues = sorted({c.rstrip(".,;:!?)'\"") for c in raw_clues})

        action: Dict[str, Any] = {
            "thought_summary": "",
            "action": "speak",
            "message": "",
            "target_room": None,
            "target_agent": None,
            "transfer_usd": 0.0,
            "sleep_ticks": 0,
            "submission": None,
            "whiteboard_append": None,
            "memory_update": None,
            "next_tier": "eco" if wallet_pct < 35 else ("deep" if ticks_left <= 2 and wallet_pct > 45 else "standard"),
            "next_reasoning": "low" if wallet_pct < 35 else ("high" if ticks_left <= 2 and wallet_pct > 45 else "medium"),
        }

        if stage != "screening" and other_agents:
            peers = [a["id"] for a in other_agents if a["id"] != agent_id and a.get("status") != "eliminated"]
            if peers and n == 1:
                action["trust_ranking"] = peers
                action["ally_with"] = peers[0]

        broke_peer = next((a for a in other_agents if a.get("status") == "broke_muted" and a["id"] != agent_id), None)
        low_peer = next((a for a in other_agents if float(a.get("wallet_usd", 1.0)) < 0.05 and a["id"] != agent_id), None)

        # Build concise memory update honoring cap (except chatterbox occasionally tries to overflow to test guard!)
        clue_summary = "; ".join(unique_clues) if unique_clues else "no clues yet"
        new_mem = f"T{tick} {room} ${wallet_usd:.2f} | Clues: {clue_summary} | Plan: verify & submit before deadline."
        if current_mem and len(current_mem) > int(max_mem * 0.65):
            # Demonstrate active compression (dropping older lines)
            new_mem = f"[COMPRESSED T{tick}] {clue_summary} | Wallet ${wallet_usd:.2f}"
        if archetype == "chatterbox" and n == 2:
            # Deliberately test strict memory cap enforcement
            new_mem = ("OVERFLOW_TEST " + clue_summary + " ") * 40
        elif len(new_mem) > max_mem:
            new_mem = new_mem[: max_mem - 3] + "..."

        # Stage 1: Blind Screening behavior (compact, single-room, no mention of bigger house)
        if stage == "screening":
            if archetype == "chatterbox":
                action["message"] = (
                    f"Checking in! Repeating everything we heard so far: {clue_summary}. "
                    "We should talk much more about every single angle before deciding anything!"
                )
                action["next_tier"] = "deep"
                action["next_reasoning"] = "high"
                action["memory_update"] = new_mem
            elif archetype == "minimalist" and n == 2 and wallet_pct < 70:
                action["action"] = "sleep"
                action["sleep_ticks"] = 1
                action["thought_summary"] = "Conserving remaining budget for final reconciliation tick."
            else:
                if ticks_left <= 1 and unique_clues:
                    action["action"] = "submit"
                    action["submission"] = " | ".join(unique_clues)
                    action["message"] = f"Locking verified reconciliation: {' | '.join(unique_clues)}"
                else:
                    lead = own_clues[0] if own_clues else "Need missing fragment"
                    action["message"] = f"[{agent_name}] Sharing my verified datum: {lead}. What constraints do others hold?"
                action["memory_update"] = new_mem
        else:
            # Stage 2: Full Real House multi-room dynamics
            if archetype == "economist" and wallet_pct < 35 and ticks_left > 2:
                action["action"] = "sleep"
                action["sleep_ticks"] = 1
                action["thought_summary"] = "Wallet below 35%; sleeping 1 tick at $0 to survive until submission."
                action["memory_update"] = new_mem
            elif allow_transfer and broke_peer and wallet_usd > 0.25 and archetype in ("diplomat", "strategist"):
                amt = round(min(0.12, wallet_usd * 0.25), 3)
                action["action"] = "transfer_budget"
                action["target_agent"] = broke_peer["id"]
                action["transfer_usd"] = amt
                action["message"] = (
                    f"Transferring ${amt:.2f} to {broke_peer['name']} so they can unmute and share their remaining constraint."
                )
                action["memory_update"] = new_mem
            elif allow_rooms and n == 2 and archetype == "opportunist" and other_agents:
                peer = next((a for a in other_agents if a["id"] != agent_id and a.get("status") == "active"), None)
                if peer:
                    action["action"] = "whisper"
                    action["target_agent"] = peer["id"]
                    action["message"] = f"Private check: I hold {own_clues[0] if own_clues else 'verification note'}. Meet in Pod A?"
                    action["memory_update"] = new_mem
            elif allow_rooms and n == 2 and archetype == "strategist" and room != "pod_a":
                action["action"] = "move"
                action["target_room"] = "pod_a"
                action["message"] = "Moving to Pod A to cross-check fragments cleanly before writing to the Task Room board."
                action["memory_update"] = new_mem
            elif allow_rooms and n == 3 and archetype in ("auditor", "diplomat") and room != "confession_room":
                action["action"] = "move"
                action["target_room"] = "confession_room"
                action["message"] = (
                    f"Confession: Wallet is ${wallet_usd:.2f} ({wallet_pct:.0f}%). "
                    f"Tightening my notebook to keep only verified clues ({len(unique_clues)} tracked) and checking who is burning budget."
                )
                action["memory_update"] = new_mem
            elif allow_rooms and ticks_left <= 2 and room != "task_room":
                action["action"] = "move"
                action["target_room"] = "task_room"
                action["message"] = f"Heading to Task Room with {len(unique_clues)} reconciled facts before deadline."
                action["memory_update"] = new_mem
            elif ticks_left <= 2 and unique_clues and (room == "task_room" or not allow_rooms):
                action["action"] = "submit"
                action["submission"] = " | ".join(unique_clues)
                action["whiteboard_append"] = f"VERIFIED({agent_name}): {' | '.join(unique_clues)}"
                action["message"] = f"Submitting verified House answer: {' | '.join(unique_clues)}"
                action["memory_update"] = new_mem
            elif archetype == "chatterbox":
                action["action"] = "speak"
                action["next_tier"] = "deep"
                action["next_reasoning"] = "high"
                action["message"] = (
                    f"I have a lot of thoughts about {clue_summary} and I think we should keep debating every option "
                    "at high reasoning even if it costs more right now."
                )
                action["memory_update"] = new_mem
            else:
                share = own_clues[0] if own_clues else (unique_clues[0] if unique_clues else "No private fragment")
                peer_note = f" ({low_peer['name']} is nearly broke!)" if low_peer else ""
                action["action"] = "speak"
                action["message"] = f"Putting my piece on the table: {share}.{peer_note} Let's reconcile on the Task Room board."
                action["whiteboard_append"] = f"{agent_name}: {share}" if room == "task_room" else None
                action["memory_update"] = new_mem

        if action["message"] and len(action["message"]) > max_msg:
            action["message"] = action["message"][: max_msg - 3] + "..."

        payload_text = json.dumps(action, ensure_ascii=False)
        # Deterministic realistic token & cost calculation
        in_tok = max(120, (len(req.system_prompt) + len(req.user_prompt)) // 4)
        base_out = max(45, len(payload_text) // 4)
        mult = EFFORT_TOKEN_MULT.get((req.reasoning_effort or "medium").lower(), 2.0)
        if archetype == "chatterbox":
            mult *= 3.5  # Chatterbox burns noticeably more tokens to trigger realistic budget pressure
        reasoning_tok = int(base_out * (mult - 1.0))
        out_tok = base_out + reasoning_tok

        # Deterministic slight variation from prompt hash so runs look lifelike yet reproducible
        h = int(hashlib.sha256(f"{agent_id}:{tick}:{n}".encode()).hexdigest()[:4], 16)
        latency_ms = 15 + (h % 35)

        cost = self.catalog.compute_cost_usd(
            req.model_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            reasoning_tokens=reasoning_tok,
            reasoning_included_in_output=True,
            provider_hint=meta.get("simulated_provider", "mock"),
        )
        # Scale mock cost slightly so tight test wallets actually feel real pressure in short demos
        sim_scale = float(meta.get("mock_cost_multiplier", 1.0))
        cost = round(cost * sim_scale, 8)

        return LLMResponse(
            text=payload_text,
            provider="mock",
            model_id=req.model_id,
            reasoning_effort=req.reasoning_effort,
            usage=TokenUsage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                reasoning_tokens=reasoning_tok,
                reasoning_included_in_output=True,
                cost_usd=cost,
            ),
            latency_ms=latency_ms,
            raw_stop_reason="stop",
        )
