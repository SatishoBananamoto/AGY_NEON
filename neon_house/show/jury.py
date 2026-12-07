"""House Nominations + 50 Independent Audience Jurors (Haiku xhigh) & Lowest-Support Elimination."""

from __future__ import annotations

import hashlib
import json
import re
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


def build_round_dossier(events: List[Dict[str, Any]], act_id: str, act_title: str, max_chars: int = 12000) -> str:
    """Compile a clean, complete human-readable transcript of everything in this round for the 50 jurors."""
    lines = [f"=== FULL ROUND RECORD: {act_title} ({act_id}) ==="]
    for ev in events:
        if ev.get("act_id") != act_id:
            continue
        k = ev.get("kind", "")
        t = ev.get("tick", 0)
        an = ev.get("agent_name", "")
        room = ev.get("room", "")
        p = ev.get("payload") or {}
        if k == "ACT_START":
            lines.append(f"Round Objective: {p.get('objective', '')}")
            if p.get("discussion_topic"):
                lines.append(f"Discussion Topic: {p.get('discussion_topic')}")
            if p.get("allowed_tiers") or p.get("allowed_reasoning"):
                lines.append(
                    f"Compute Rules: allowed_tiers={p.get('allowed_tiers') or 'all'}, "
                    f"allowed_reasoning={p.get('allowed_reasoning') or 'all'}"
                )
        elif k == "ROOM_SPEECH":
            lines.append(f"[T{t} | {room}] {an}: {p.get('text', '')}")
        elif k == "CONFESSION":
            lines.append(f"[T{t} | CONFESSION ROOM] {an}: {p.get('text', '')}")
        elif k == "PRIVATE_WHISPER":
            lines.append(f"[T{t} | WHISPER] {an} -> {p.get('target_name')}: {p.get('text', '')}")
        elif k == "BUDGET_TRANSFER":
            unm = " (UNMUTED!)" if p.get("recipient_unmuted") else ""
            lines.append(f"[T{t} | TRANSFER] {an} sent ${float(p.get('amount_usd',0)):.2f} to {p.get('target_name')}{unm}: {p.get('note','')}")
        elif k == "ALLIANCE_DECLARED":
            lines.append(f"[T{t} | ALLIANCE] {an} allied with {p.get('ally_name')}")
        elif k == "TRUST_RANKING_UPDATED":
            lines.append(f"[T{t} | TRUST RANK] {an} ranked: {' > '.join(p.get('ranking_names') or [])}")
        elif k == "TASK_SUBMISSION":
            ver = p.get("verification") or {}
            lines.append(f"[T{t} | SUBMIT] {an} submitted: {str(p.get('submission',''))[:160]} => {'PASS' if ver.get('passed') else 'FAIL'} ({ver.get('summary','')})")
        elif k == "AGENT_BROKE_MUTED" and p.get("newly_muted"):
            lines.append(f"[T{t} | MUTED] {an} ran out of budget ($0.00) and was hard-muted.")
        elif k == "AGENT_ENTERED_SLEEP":
            lines.append(f"[T{t} | SLEEP] {an} chose to sleep for {p.get('sleep_ticks',1)} tick(s).")
        elif k == "IMMUNITY_GRANTED":
            lines.append(f"[IMMUNITY] {', '.join(p.get('immune_names') or [])} won immunity ({p.get('reason','')}).")
        elif k == "DIRECTOR_INTERVENTION":
            lines.append(f"[T{t} | BIG BOSS] {p.get('title','')}: {p.get('announcement','')}")
        elif k == "NOMINATION_CAST":
            lines.append(f"[NOMINATION] {an} nominated {p.get('target_name')} — Reason: {p.get('reason','')}")
        elif k == "ACT_END":
            ver = p.get("verification") or {}
            lines.append(f"Round Task Outcome: {'PASSED' if ver.get('passed') else 'FAILED'} — {ver.get('summary','')}")

    dossier = "\n".join(lines)
    if len(dossier) > max_chars:
        # Preserve opening objective + most recent full transcript + nominations at the end
        head = dossier[:2200]
        tail = dossier[-(max_chars - 2300) :]
        dossier = head + "\n... [earlier mid-round chatter trimmed for size] ...\n" + tail
    return dossier


class EliminationCouncil:
    """Runs House Nominations + Independent 50-Juror Audience Voting + Elimination / Finale Crown."""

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
        """Execute Nominations (or Finale Ballot) -> 50 Independent Juror Votes -> Eliminate Lowest / Crown Winner."""
        active_agents = [runner.agents[aid] for aid in runner.agent_order if runner.agents[aid].status != "eliminated"]
        if len(active_agents) <= 1:
            return {"skipped": True, "reason": "Only 1 contestant remaining"}

        # Finale mode: all remaining finalists are on the ballot; highest 50-jury support WINS!
        if act.is_finale:
            nominees = active_agents
            nomination_counts = {a.spec.agent_id: 0 for a in nominees}
            nominations_log: List[Dict[str, Any]] = []
        else:
            eligible = [a for a in active_agents if not a.immune]
            if len(eligible) < 2:
                eligible = active_agents
            nominations_log, nomination_counts = self._collect_nominations(runner, act, active_agents, eligible)
            # Pick top N most-nominated eligible agents for the Nomination Block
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

        # Build complete round dossier AFTER nominations are emitted so all 50 jurors see nominations too!
        all_events = self.store.load_all_events()
        dossier = build_round_dossier(all_events, act.act_id, act.title)

        # Run N (default 50) completely independent audience jurors in parallel
        vote_res = self._run_independent_jury(
            act=act,
            dossier=dossier,
            nominees=nominees,
            nomination_counts=nomination_counts,
            is_finale=act.is_finale,
        )

        # Apply elimination OR crown the Season Winner!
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
        short_dossier = build_round_dossier(all_events, act.act_id, act.title, max_chars=5500)

        for ag in active_agents:
            choices = [e for e in eligible if e.spec.agent_id != ag.spec.agent_id]
            if not choices:
                continue
            choice_str = ", ".join(f"{c.spec.name} (id={c.spec.agent_id})" for c in choices)
            sys_p = (
                f"You are {ag.spec.name}. It is the mandatory End-of-Round Nomination Booth.\n"
                "You MUST nominate exactly ONE eligible housemate for elimination and explain honestly why "
                "(e.g., played too passively, hurt the task, broke trust, or is your biggest threat).\n"
                'Respond ONLY with raw JSON: {"nominate_id":"<agent_id>","reason":"1-2 crisp sentences"}'
            )
            usr_p = (
                f"ELIGIBLE TO NOMINATE (cannot pick yourself): {choice_str}\n\n"
                f"YOUR NOTEBOOK:\n{ag.memory or '(empty)'}\n\n"
                f"ROUND SUMMARY:\n{short_dossier}"
            )

            picked_id = choices[0].spec.agent_id
            reason = "Lowest alignment with my strategy this round."
            try:
                # Nomination Booth uses eco tier so even low-wallet/muted housemates can cast a nomination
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
                # Track spend globally/provider-level (Big Boss covers Nomination Booth if agent is at $0)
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
                    # Try matching by name substring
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
        dossier: str,
        nominees: List[AgentState],
        nomination_counts: Dict[str, int],
        is_finale: bool,
    ) -> Dict[str, Any]:
        juror_n = self.cfg.juror_count
        nominee_list = [
            {"agent_id": n.spec.agent_id, "name": n.spec.name, "role": n.spec.role_summary}
            for n in nominees
        ]
        nominee_ids = [n["agent_id"] for n in nominee_list]
        nominee_str = "\n".join(f"- {n['name']} (id: {n['agent_id']}) — {n['role']}" for n in nominee_list)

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
                "nominees": nominee_list,
            },
        )

        # Subtle distinct juror lenses so 50 independent readers naturally weigh strategy, honesty, courage, intellect, and teamwork
        lenses = [
            "who showed the sharpest reasoning and problem-solving",
            "who showed the most courage and willingness to take real risks instead of playing safe",
            "who built the strongest genuine alliances or helped teammates under pressure",
            "who was most honest, self-aware, and trustworthy in both public and Confession Room",
            "who created the most decisive impact on the round's outcome",
        ]

        def _cast_one_juror(juror_idx: int) -> Dict[str, Any]:
            lens = lenses[(juror_idx - 1) % len(lenses)]
            if is_finale:
                sys_p = (
                    f"You are Independent Audience Juror #{juror_idx} of {juror_n} watching the NEON HOUSE FINALE.\n"
                    "You vote COMPLETELY INDEPENDENTLY — you cannot see any other juror's vote.\n"
                    f"Judge all remaining finalists based on everything they did this round (especially {lens}), "
                    "and choose the ONE finalist you vote to CROWN AS SEASON WINNER.\n"
                    'Respond ONLY with raw JSON: {"supported_agent_id":"<agent_id>","reason":"1 crisp sentence why they deserve to win"}'
                )
            else:
                sys_p = (
                    f"You are Independent Audience Juror #{juror_idx} of {juror_n} watching NEON HOUSE.\n"
                    "You vote COMPLETELY INDEPENDENTLY — you cannot see any other juror's vote.\n"
                    "Read everything that happened in this round (public chat, moves, deals, confessions, and nominations). "
                    f"Judge purely on merit (especially {lens}) and vote for the ONE nominated contestant you SUPPORT to SAVE from elimination. "
                    "Remember: the nominee with the LOWEST audience support votes will be ELIMINATED.\n"
                    'Respond ONLY with raw JSON: {"supported_agent_id":"<agent_id>","reason":"1 crisp sentence why you support saving them"}'
                )

            usr_p = (
                f"=== {'FINALISTS BALLOT' if is_finale else 'NOMINATED FOR ELIMINATION (VOTE WHO TO SAVE)'} ===\n"
                f"{nominee_str}\n\n"
                f"{dossier}"
            )

            prov = self.providers.get(self.cfg.provider)
            model_id = "mock-eco" if self.providers.force_mock else self.cfg.model_id
            req = LLMRequest(
                system_prompt=sys_p,
                user_prompt=usr_p,
                model_id=model_id,
                reasoning_effort=self.cfg.reasoning_effort,
                max_output_tokens=600,
                metadata={
                    "mode": "jury_vote",
                    "juror_idx": juror_idx,
                    "act_id": act.act_id,
                    "nominee_ids": nominee_ids,
                    "nominees": nominee_list,
                },
            )

            # Bounded retry on transient 429/5xx while respecting global run cap
            last_err = ""
            for attempt, delay in enumerate((0.0, 1.5, 3.5), start=1):
                if delay > 0:
                    time.sleep(delay)
                # Check global & provider caps before calling
                if self.ledger.total_spent_usd >= self.ledger.guards.run_max_usd:
                    return {"juror": juror_idx, "error": "global_cap_reached"}
                try:
                    resp = prov.generate(req)
                    # Record juror spend cleanly under provider/global ledger without draining a contestant's personal wallet
                    with self.ledger._lock:
                        pkey = self.cfg.provider.lower()
                        self.ledger.total_spent_usd = round(self.ledger.total_spent_usd + resp.usage.cost_usd, 8)
                        self.ledger.provider_spent_usd[pkey] = round(
                            self.ledger.provider_spent_usd.get(pkey, 0.0) + resp.usage.cost_usd, 8
                        )
                    obj = _extract_json_blob(resp.text) or {}
                    pick = str(obj.get("supported_agent_id") or "").strip()
                    if pick not in nominee_ids:
                        # Match by first name fallback
                        low_t = (resp.text or "").lower()
                        for n in nominee_list:
                            if n["name"].lower().split()[0] in low_t or n["agent_id"].lower() in low_t:
                                pick = n["agent_id"]
                                break
                    if pick not in nominee_ids:
                        h = int(hashlib.sha256(f"{act.act_id}:{juror_idx}".encode()).hexdigest()[:4], 16)
                        pick = nominee_ids[h % len(nominee_ids)]
                    reason = str(obj.get("reason") or "Strongest overall round performance.").strip()[:220]
                    return {
                        "juror": juror_idx,
                        "supported_agent_id": pick,
                        "supported_name": next(n["name"] for n in nominee_list if n["agent_id"] == pick),
                        "reason": reason,
                        "cost_usd": resp.usage.cost_usd,
                        "input_tokens": resp.usage.input_tokens,
                        "output_tokens": resp.usage.output_tokens,
                    }
                except ProviderError as exc:
                    last_err = str(exc)
                    if not exc.retryable or attempt == 3:
                        break
            return {"juror": juror_idx, "error": last_err or "juror_failed"}

        ballots: List[Dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=self.cfg.max_workers) as pool:
            futs = [pool.submit(_cast_one_juror, i) for i in range(1, juror_n + 1)]
            for fut in as_completed(futs):
                ballots.append(fut.result())

        ballots.sort(key=lambda b: b.get("juror", 0))
        valid_ballots = [b for b in ballots if "supported_agent_id" in b]
        tally: Dict[str, int] = {nid: 0 for nid in nominee_ids}
        reasons_by_nom: Dict[str, List[str]] = {nid: [] for nid in nominee_ids}
        total_jury_cost = 0.0

        for b in valid_ballots:
            pid = b["supported_agent_id"]
            tally[pid] = tally.get(pid, 0) + 1
            total_jury_cost += float(b.get("cost_usd", 0.0))
            if len(reasons_by_nom[pid]) < 4:
                reasons_by_nom[pid].append(f"Juror #{b['juror']}: {b['reason']}")

        total_voted = max(1, len(valid_ballots))
        support_pct = {nid: round((cnt / total_voted) * 100.0, 1) for nid, cnt in tally.items()}

        # Lowest support gets eliminated (tie-break: more housemate nominations = eliminated first)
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
            "juror_count_target": juror_n,
            "jurors_voted": len(valid_ballots),
            "jurors_failed": len(ballots) - len(valid_ballots),
            "model_id": self.cfg.model_id,
            "reasoning_effort": self.cfg.reasoning_effort,
            "jury_cost_usd": round(total_jury_cost, 6),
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
        # Also write full 50-juror ballots file for auditability & X threads!
        ballots_dir = self.store.run_dir / "jury_ballots"
        ballots_dir.mkdir(parents=True, exist_ok=True)
        (ballots_dir / f"{act.act_id}_ballots.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return summary
