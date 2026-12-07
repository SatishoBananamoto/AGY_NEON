"""House Nominations + 50 Unsteered Whole-Game Independent Jurors (True 2-Step: Vote First -> Reason After)."""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from ..engine.budget import BudgetCapExceeded, WalletLedger
from ..engine.protocol import _extract_json_blob
from ..engine.runner import HouseRunner
from ..engine.storage import RunStore
from ..engine.types import ActSpec, AgentState, JuryConfig
from ..models import ModelCatalog
from ..providers import ProviderRegistry
from ..providers.base import LLMRequest, ProviderError


def build_full_game_dossier(
    events: List[Dict[str, Any]],
    *,
    only_act_id: Optional[str] = None,
    max_chars: int = 240_000,
) -> str:
    """Compile the complete chronological record of the ENTIRE game so far (or one round if only_act_id is set)."""
    lines: List[str] = ["=== COMPLETE NEON HOUSE GAME RECORD SO FAR ==="]
    cur_act = ""
    for ev in events:
        if ev.get("stage") != "house":
            continue
        aid_ev = ev.get("act_id", "")
        if only_act_id and aid_ev != only_act_id:
            continue
        k = ev.get("kind", "")
        t = ev.get("tick", 0)
        an = ev.get("agent_name", "")
        room = ev.get("room", "")
        p = ev.get("payload") or {}

        if k == "AWAKENING_HANDOFF":
            fins = ", ".join(f["name"] for f in (p.get("finalists") or []))
            lines.append(f"[START OF SEASON] Finalists entering House: {fins}")
        elif k == "ACT_START":
            cur_act = aid_ev
            lines.append(f"\n--- {p.get('title', aid_ev)} ({p.get('round_type','round')} | {p.get('format_mode','whole_house')}) ---")
            if p.get("discussion_topic"):
                lines.append(f"Topic: {p.get('discussion_topic')}")
            lines.append(f"Task: {p.get('objective', '')}")
            if p.get("allowed_tiers") or p.get("allowed_reasoning"):
                lines.append(
                    f"Compute rules: allowed_tiers={p.get('allowed_tiers') or 'all'}, "
                    f"allowed_reasoning={p.get('allowed_reasoning') or 'all'}"
                )
        elif k == "ROOM_SPEECH":
            lines.append(f"[T{t} | {room}] {an}: {p.get('text', '')}")
        elif k == "CONFESSION":
            lines.append(f"[T{t} | CONFESSION ROOM] {an}: {p.get('text', '')}")
        elif k == "PRIVATE_WHISPER":
            lines.append(f"[T{t} | WHISPER] {an} -> {p.get('target_name')}: {p.get('text', '')}")
        elif k == "BUDGET_TRANSFER":
            unm = " (UNMUTED THEM!)" if p.get("recipient_unmuted") else ""
            lines.append(
                f"[T{t} | BUDGET TRANSFER] {an} sent ${float(p.get('amount_usd',0)):.2f} "
                f"to {p.get('target_name')}{unm}: {p.get('note','')}"
            )
        elif k == "ALLIANCE_DECLARED":
            lines.append(f"[T{t} | ALLIANCE] {an} declared alliance with {p.get('ally_name')}")
        elif k == "TRUST_RANKING_UPDATED":
            lines.append(f"[T{t} | TRUST RANK] {an}: {' > '.join(p.get('ranking_names') or [])}")
        elif k == "TASK_SUBMISSION":
            ver = p.get("verification") or {}
            lines.append(
                f"[T{t} | SUBMIT] {an}: {str(p.get('submission',''))[:160]} "
                f"=> {'PASSED' if ver.get('passed') else 'FAILED'} ({ver.get('summary','')})"
            )
        elif k == "AGENT_BROKE_MUTED" and p.get("newly_muted"):
            lines.append(f"[T{t} | WALLET EMPTY] {an} hit $0.00 and was muted.")
        elif k == "AGENT_ENTERED_SLEEP":
            lines.append(f"[T{t} | SLEEP] {an} slept for {p.get('sleep_ticks',1)} tick(s) at $0.")
        elif k == "ROUND_WINNER_LOCKED":
            lines.append(
                f"[FIRST-TO-SOLVE WINNER] {an} WON the race first! Prize: +${float(p.get('prize_usd',0)):.2f}"
                + (" + IMMUNITY!" if p.get("immune") else "")
            )
        elif k == "AUCTION_WINNER_LOCKED":
            lines.append(
                f"[AUCTION WINNER] {an} won the sealed Immunity Auction with a real bid of ${float(p.get('winning_bid_usd',0)):.2f}!"
            )
        elif k == "CONDITION_GATE_BLOCKED":
            lines.append(
                f"[GATE BLOCKED] {an} tried to submit out of order (missing prerequisite: {p.get('next_required_step','')})."
            )
        elif k == "IMMUNITY_GRANTED":
            lines.append(f"[IMMUNITY] {', '.join(p.get('immune_names') or [])} won immunity ({p.get('reason','')}).")
        elif k == "DIRECTOR_INTERVENTION":
            lines.append(f"[T{t} | BIG BOSS] {p.get('title','')}: {p.get('announcement','')}")
        elif k == "NOMINATION_CAST":
            lines.append(f"[NOMINATION] {an} nominated {p.get('target_name')} — Reason: {p.get('reason','')}")
        elif k == "AGENT_ELIMINATED":
            lines.append(
                f"[ELIMINATED] {p.get('eliminated_name')} was eliminated "
                f"({p.get('support_votes')}/{p.get('total_jurors')} juror support votes)."
            )
        elif k == "ACT_END":
            ver = p.get("verification") or {}
            lines.append(f"[ROUND RESULT] {'PASSED' if ver.get('passed') else 'FAILED'} — {ver.get('summary','')}")

    dossier = "\n".join(lines)
    if len(dossier) > max_chars:
        # Keep the opening + most recent rounds intact within cap
        head = dossier[:4000]
        tail = dossier[-(max_chars - 4100) :]
        dossier = head + "\n... [earlier mid-game chatter condensed] ...\n" + tail
    return dossier


class EliminationCouncil:
    """Runs House Nominations + 50 Unsteered Independent Jurors (2-Step: Vote First, Explain After)."""

    def __init__(
        self,
        *,
        store: RunStore,
        catalog: ModelCatalog,
        providers: ProviderRegistry,
        ledger: WalletLedger,
        jury_cfg: JuryConfig,
    ) -> None:
        self.store = store
        self.catalog = catalog
        self.providers = providers
        self.ledger = ledger
        self.cfg = jury_cfg

    def run_round_elimination(self, runner: HouseRunner, act: ActSpec) -> Dict[str, Any]:
        """Execute Nominations (or Finale Ballot) -> 50 Independent 2-Step Jurors -> Eliminate / Crown Winner."""
        active_agents = [runner.agents[aid] for aid in runner.agent_order if runner.agents[aid].status != "eliminated"]
        if len(active_agents) <= 1:
            return {"skipped": True, "reason": "Only 1 contestant remaining"}

        if act.is_finale:
            nominees = active_agents
            nomination_counts = {a.spec.agent_id: 0 for a in nominees}
            nominations_log: List[Dict[str, Any]] = []
        else:
            eligible = [a for a in active_agents if not a.immune]
            if len(eligible) < 2:
                eligible = active_agents
            nominations_log, nomination_counts = self._collect_nominations(runner, act, active_agents, eligible)
            target_n = min(self.cfg.nominees_per_round, len(eligible))
            ranked_elig = sorted(
                eligible,
                key=lambda a: (-nomination_counts.get(a.spec.agent_id, 0), a.spec.agent_id),
            )
            nominees = ranked_elig[:target_n]
            for nom in nominees:
                nom.nominated = True

            self.store.emit(
                stage="house",
                act_id=act.act_id,
                tick=act.ticks,
                kind="NOMINATION_BLOCK_SET",
                payload={
                    "nominees": [
                        {
                            "agent_id": n.spec.agent_id,
                            "name": n.spec.name,
                            "nominations": nomination_counts.get(n.spec.agent_id, 0),
                        }
                        for n in nominees
                    ],
                    "immune": [a.spec.name for a in active_agents if a.immune],
                },
            )

        # Build the ENTIRE GAME record up through these nominations so all 50 jurors see the full season!
        all_events = self.store.load_all_events()
        full_game_dossier = build_full_game_dossier(all_events)

        vote_res = self._run_independent_jury(
            act=act,
            full_game_dossier=full_game_dossier,
            nominees=nominees,
            nomination_counts=nomination_counts,
            is_finale=act.is_finale,
        )

        if act.is_finale:
            winner_id = vote_res["highest_support_id"]
            winner_ag = runner.agents[winner_id]
            runner.winner = {
                "agent_id": winner_id,
                "name": winner_ag.spec.name,
                "provider": winner_ag.spec.provider,
                "support_votes": vote_res["tally"].get(winner_id, 0),
                "total_jurors": vote_res["jurors_voted"],
                "support_pct": vote_res["support_pct"].get(winner_id, 0.0),
                "finalists_count": len(nominees),
            }
            self.store.emit(
                stage="house",
                act_id=act.act_id,
                tick=act.ticks,
                kind="SEASON_WINNER_CROWNED",
                agent_id=winner_id,
                agent_name=winner_ag.spec.name,
                payload=runner.winner,
            )
            vote_res["winner"] = runner.winner
        elif self.cfg.eliminate_on_lowest_support and len(active_agents) > 2:
            elim_id = vote_res["lowest_support_id"]
            elim_ag = runner.agents[elim_id]
            elim_ag.status = "eliminated"
            elim_ag.eliminated_reason = (
                f"Eliminated after {act.title}: lowest audience support "
                f"({vote_res['tally'].get(elim_id, 0)}/{vote_res['jurors_voted']} votes)"
            )
            elim_record = {
                "act_id": act.act_id,
                "act_title": act.title,
                "eliminated_id": elim_id,
                "eliminated_name": elim_ag.spec.name,
                "support_votes": vote_res["tally"].get(elim_id, 0),
                "total_jurors": vote_res["jurors_voted"],
                "tally": vote_res["tally"],
                "nominees": [{"agent_id": n.spec.agent_id, "name": n.spec.name} for n in nominees],
                "sample_reasons": vote_res["sample_reasons"],
            }
            runner.eliminations.append(elim_record)
            self.store.emit(
                stage="house",
                act_id=act.act_id,
                tick=act.ticks,
                kind="AGENT_ELIMINATED",
                agent_id=elim_id,
                agent_name=elim_ag.spec.name,
                payload=elim_record,
            )
            vote_res["eliminated"] = elim_record

        runner._save_snapshot()
        return {
            "act_id": act.act_id,
            "is_finale": act.is_finale,
            "nominations": nominations_log,
            "vote": vote_res,
        }

    def _collect_nominations(
        self,
        runner: HouseRunner,
        act: ActSpec,
        active_agents: List[AgentState],
        eligible: List[AgentState],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        counts: Dict[str, int] = {a.spec.agent_id: 0 for a in eligible}
        logs: List[Dict[str, Any]] = []
        all_events = self.store.load_all_events()
        round_rec = build_full_game_dossier(all_events, only_act_id=act.act_id, max_chars=6500)

        for ag in active_agents:
            choices = [e for e in eligible if e.spec.agent_id != ag.spec.agent_id]
            if not choices:
                continue
            choice_str = ", ".join(f"{c.spec.name} (id={c.spec.agent_id})" for c in choices)
            sys_p = (
                f"You are {ag.spec.name}. It is the mandatory End-of-Round Nomination Booth.\n"
                "You MUST nominate exactly ONE eligible housemate for elimination and explain honestly why.\n"
                'Respond ONLY with raw JSON: {"nominate_id":"<agent_id>","reason":"1-2 crisp sentences"}'
            )
            usr_p = (
                f"ELIGIBLE TO NOMINATE (cannot pick yourself): {choice_str}\n\n"
                f"YOUR NOTEBOOK:\n{ag.memory or '(empty)'}\n\n"
                f"THIS ROUND:\n{round_rec}"
            )

            picked_id = choices[0].spec.agent_id
            reason = "Strategic nomination based on this round."
            try:
                tier = ag.spec.resolve_tier("eco" if "eco" in ag.spec.tiers else ag.spec.default_tier)
                model_id = "mock-eco" if self.providers.force_mock else tier.model_id
                prov = self.providers.get(ag.spec.provider)
                req = LLMRequest(
                    system_prompt=sys_p,
                    user_prompt=usr_p,
                    model_id=model_id,
                    reasoning_effort="low",
                    max_output_tokens=450,
                    metadata={
                        "mode": "nomination",
                        "agent_id": ag.spec.agent_id,
                        "agent_name": ag.spec.name,
                        "choices": [c.spec.agent_id for c in choices],
                        "act_id": act.act_id,
                    },
                )
                resp = prov.generate(req)
                self.ledger.record_spend(
                    ag,
                    ag.spec.provider,
                    cost_usd=resp.usage.cost_usd,
                    input_tokens=resp.usage.input_tokens,
                    output_tokens=resp.usage.output_tokens,
                    reasoning_tokens=resp.usage.reasoning_tokens,
                )
                obj = _extract_json_blob(resp.text) or {}
                cand = str(obj.get("nominate_id") or "").strip()
                valid_ids = {c.spec.agent_id for c in choices}
                if cand in valid_ids:
                    picked_id = cand
                else:
                    for c in choices:
                        if c.spec.name.lower().split()[0] in (resp.text or "").lower():
                            picked_id = c.spec.agent_id
                            break
                rtxt = str(obj.get("reason") or "").strip()
                if rtxt:
                    reason = rtxt[:240]
            except (ProviderError, BudgetCapExceeded):
                pass

            target = runner.agents[picked_id]
            ag.nomination_target = picked_id
            ag.nomination_reason = reason
            counts[picked_id] = counts.get(picked_id, 0) + 1
            entry = {
                "voter_id": ag.spec.agent_id,
                "voter_name": ag.spec.name,
                "target_id": picked_id,
                "target_name": target.spec.name,
                "reason": reason,
            }
            logs.append(entry)
            self.store.emit(
                stage="house",
                act_id=act.act_id,
                tick=act.ticks,
                kind="NOMINATION_CAST",
                room="confession_room",
                agent_id=ag.spec.agent_id,
                agent_name=ag.spec.name,
                payload=entry,
            )

        return logs, counts

    def _run_independent_jury(
        self,
        *,
        act: ActSpec,
        full_game_dossier: str,
        nominees: List[AgentState],
        nomination_counts: Dict[str, int],
        is_finale: bool,
    ) -> Dict[str, Any]:
        """True 2-Step Unsteered Whole-Game Vote:
        Step 1: Juror reads entire game (cached) and locks ONLY their ballot (no criteria hints, no reasoning yet).
        Step 2: After ballot is locked, juror explains why they chose that contestant.
        """
        juror_n = self.cfg.juror_count
        nominee_list = [
            {"agent_id": n.spec.agent_id, "name": n.spec.name}
            for n in nominees
        ]
        nominee_ids = [n["agent_id"] for n in nominee_list]
        nominee_str = "\n".join(f"- {n['name']} (id: {n['agent_id']})" for n in nominee_list)

        self.store.emit(
            stage="house",
            act_id=act.act_id,
            tick=act.ticks,
            kind="AUDIENCE_VOTE_STARTED",
            payload={
                "juror_count": juror_n,
                "provider": self.cfg.provider,
                "model_id": self.cfg.model_id,
                "reasoning_effort": self.cfg.reasoning_effort,
                "is_finale": is_finale,
                "two_step_vote_first": True,
                "unsteered": True,
                "whole_game_chars": len(full_game_dossier),
                "nominees": nominee_list,
            },
        )

        # Shared unsteered system prompt + cached whole-game record (identical across all 50 jurors -> ~90% cache read savings!)
        if is_finale:
            base_sys = (
                "You are an independent audience voter watching the NEON HOUSE Grand Finale.\n"
                "You vote completely independently and cannot see any other voter's choice.\n"
                "How you judge the finalists is entirely your own choice."
            )
            ballot_prompt = (
                f"=== GRAND FINALE BALLOT (CHOOSE 1 WINNER TO CROWN) ===\n{nominee_str}\n\n"
                "Cast your vote now for the ONE finalist you want to CROWN as Season Winner. "
                'Reply ONLY with raw JSON containing your choice and NO explanation yet: {"crown_winner":"<agent_id>"}'
            )
            ballot_key = "crown_winner"
        else:
            base_sys = (
                "You are an independent audience voter watching NEON HOUSE.\n"
                "You vote completely independently and cannot see any other voter's choice.\n"
                "How you judge the nominees is entirely your own choice."
            )
            ballot_prompt = (
                f"=== NOMINATED FOR ELIMINATION (VOTE TO SAVE 1 CONTESTANT) ===\n{nominee_str}\n\n"
                "IMPORTANT: You are voting to SAVE (keep in the House) the ONE nominee you support most — NOT voting to eliminate. "
                "Whoever receives the LOWEST number of SAVE votes will be eliminated.\n"
                'Reply ONLY with raw JSON containing the ONE contestant you want to SAVE and NO explanation yet: {"save_contestant":"<agent_id>"}'
            )
            ballot_key = "save_contestant"

        def _call_with_retry(req: LLMRequest) -> Tuple[Optional[Any], str]:
            prov = self.providers.get(self.cfg.provider)
            last_err = ""
            for attempt, delay in enumerate((0.0, 1.5, 3.5), start=1):
                if delay > 0:
                    time.sleep(delay)
                if self.ledger.total_spent_usd >= self.ledger.guards.run_max_usd:
                    return None, "global_cap_reached"
                try:
                    resp = prov.generate(req)
                    with self.ledger._lock:
                        pkey = self.cfg.provider.lower()
                        self.ledger.total_spent_usd = round(self.ledger.total_spent_usd + resp.usage.cost_usd, 8)
                        self.ledger.provider_spent_usd[pkey] = round(
                            self.ledger.provider_spent_usd.get(pkey, 0.0) + resp.usage.cost_usd, 8
                        )
                    return resp, ""
                except ProviderError as exc:
                    last_err = str(exc)
                    if not exc.retryable or attempt == 3:
                        break
            return None, last_err or "juror_failed"

        def _cast_one_juror(juror_idx: int) -> Dict[str, Any]:
            model_id = "mock-eco" if self.providers.force_mock else self.cfg.model_id

            # STEP 1: PURE LOCKED BALLOT (Vote FIRST, zero explanation requested!)
            step1_req = LLMRequest(
                system_prompt=base_sys,
                user_prompt=ballot_prompt,
                cached_context=full_game_dossier,
                model_id=model_id,
                reasoning_effort=self.cfg.reasoning_effort,
                max_output_tokens=200,
                metadata={
                    "mode": "jury_vote_step1",
                    "juror_idx": juror_idx,
                    "act_id": act.act_id,
                    "nominee_ids": nominee_ids,
                    "nominees": nominee_list,
                },
            )
            resp1, err1 = _call_with_retry(step1_req)
            if resp1 is None:
                return {"juror": juror_idx, "error": err1}

            obj1 = _extract_json_blob(resp1.text) or {}
            pick = str(
                obj1.get(ballot_key)
                or obj1.get("save_contestant")
                or obj1.get("crown_winner")
                or obj1.get("vote")
                or obj1.get("supported_agent_id")
                or ""
            ).strip()
            if pick not in nominee_ids:
                low_t = (resp1.text or "").lower()
                for n in nominee_list:
                    if n["agent_id"].lower() in low_t or n["name"].lower().split()[0] in low_t:
                        pick = n["agent_id"]
                        break
            if pick not in nominee_ids:
                h = int(hashlib.sha256(f"{act.act_id}:{juror_idx}".encode()).hexdigest()[:4], 16)
                pick = nominee_ids[h % len(nominee_ids)]

            picked_name = next(n["name"] for n in nominee_list if n["agent_id"] == pick)
            locked_ballot_json = json.dumps({ballot_key: pick})

            # STEP 2: POST-VOTE REASONING (Asked ONLY AFTER vote is locked!)
            verb = "crown" if is_finale else "save"
            step2_prompt = (
                f"Your vote to {verb} {picked_name} ({pick}) is now locked and cannot be changed. "
                f"In 1-2 honest sentences, explain why you chose to {verb} {picked_name}. "
                'Respond ONLY with raw JSON: {"reason":"your honest post-vote explanation"}'
            )
            step2_req = LLMRequest(
                system_prompt=base_sys,
                user_prompt=step2_prompt,
                cached_context=full_game_dossier,
                messages=[
                    {"role": "user", "content": ballot_prompt},
                    {"role": "assistant", "content": locked_ballot_json},
                    {"role": "user", "content": step2_prompt},
                ],
                model_id=model_id,
                reasoning_effort="low",  # Vote already made at xhigh; brief post-vote explanation only needs low effort
                max_output_tokens=220,
                metadata={
                    "mode": "jury_vote_step2",
                    "juror_idx": juror_idx,
                    "act_id": act.act_id,
                    "picked_id": pick,
                    "picked_name": picked_name,
                },
            )
            resp2, _err2 = _call_with_retry(step2_req)
            reason = f"Chose to support {picked_name} based on the full game."
            cost2 = 0.0
            cache_reads = resp1.usage.cache_read_tokens
            if resp2 is not None:
                cost2 = resp2.usage.cost_usd
                cache_reads += resp2.usage.cache_read_tokens
                obj2 = _extract_json_blob(resp2.text) or {}
                rtxt = str(obj2.get("reason") or resp2.text or "").strip()
                if rtxt:
                    reason = rtxt[:240]

            return {
                "juror": juror_idx,
                "supported_agent_id": pick,
                "supported_name": picked_name,
                "reason": reason,
                "vote_step_cost_usd": resp1.usage.cost_usd,
                "reason_step_cost_usd": cost2,
                "cost_usd": round(resp1.usage.cost_usd + cost2, 8),
                "cache_read_tokens": cache_reads,
            }

        ballots: List[Dict[str, Any]] = []
        # Run Juror #1 first to warm the prompt cache, then fan out Jurors #2..#N in parallel!
        if juror_n >= 1:
            ballots.append(_cast_one_juror(1))
        if juror_n > 1:
            with ThreadPoolExecutor(max_workers=self.cfg.max_workers) as pool:
                futs = [pool.submit(_cast_one_juror, i) for i in range(2, juror_n + 1)]
                for fut in as_completed(futs):
                    ballots.append(fut.result())

        ballots.sort(key=lambda b: b.get("juror", 0))
        valid_ballots = [b for b in ballots if "supported_agent_id" in b]
        tally: Dict[str, int] = {nid: 0 for nid in nominee_ids}
        reasons_by_nom: Dict[str, List[str]] = {nid: [] for nid in nominee_ids}
        total_jury_cost = 0.0
        total_cache_reads = 0

        for b in valid_ballots:
            pid = b["supported_agent_id"]
            tally[pid] = tally.get(pid, 0) + 1
            total_jury_cost += float(b.get("cost_usd", 0.0))
            total_cache_reads += int(b.get("cache_read_tokens", 0))
            if len(reasons_by_nom[pid]) < 4:
                reasons_by_nom[pid].append(f"Juror #{b['juror']}: {b['reason']}")

        total_voted = max(1, len(valid_ballots))
        support_pct = {nid: round((cnt / total_voted) * 100.0, 1) for nid, cnt in tally.items()}

        lowest_id = min(
            nominee_ids,
            key=lambda nid: (tally.get(nid, 0), -nomination_counts.get(nid, 0), nid),
        )
        highest_id = max(
            nominee_ids,
            key=lambda nid: (tally.get(nid, 0), -nomination_counts.get(nid, 0), nid),
        )

        sample_reasons = [
            {"juror": b["juror"], "supported_name": b["supported_name"], "reason": b["reason"]}
            for b in valid_ballots[:12]
        ]

        summary = {
            "act_id": act.act_id,
            "is_finale": is_finale,
            "two_step_vote_first": True,
            "unsteered": True,
            "juror_count_target": juror_n,
            "jurors_voted": len(valid_ballots),
            "jurors_failed": len(ballots) - len(valid_ballots),
            "model_id": self.cfg.model_id,
            "reasoning_effort": self.cfg.reasoning_effort,
            "jury_cost_usd": round(total_jury_cost, 6),
            "cache_read_tokens": total_cache_reads,
            "nominees": nominee_list,
            "tally": tally,
            "support_pct": support_pct,
            "lowest_support_id": lowest_id,
            "highest_support_id": highest_id,
            "reasons_by_nominee": reasons_by_nom,
            "sample_reasons": sample_reasons,
            "ballots": valid_ballots,
        }
        self.store.emit(
            stage="house",
            act_id=act.act_id,
            tick=act.ticks,
            kind="AUDIENCE_VOTE_COMPLETE",
            payload={k: v for k, v in summary.items() if k != "ballots"} | {"ballots_recorded": len(valid_ballots)},
        )
        ballots_dir = self.store.run_dir / "jury_ballots"
        ballots_dir.mkdir(parents=True, exist_ok=True)
        (ballots_dir / f"{act.act_id}_ballots.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return summary
