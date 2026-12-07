"""Objective experimental metrics & cross-provider telemetry calculator."""

from __future__ import annotations

from typing import Any, Dict, List

from ..engine.director import jaccard_similarity


def compute_run_metrics(events: List[Dict[str, Any]], snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Compute publishable, verifiable experimental metrics from the full event log."""
    by_agent: Dict[str, Dict[str, Any]] = {}
    by_provider: Dict[str, Dict[str, Any]] = {}
    acts: Dict[str, Dict[str, Any]] = {}

    public_stream: List[tuple[str, str]] = []
    echo_pairs: Dict[str, List[float]] = {}
    bankruptcies: List[Dict[str, Any]] = []
    transfers: List[Dict[str, Any]] = []
    memory_deletions = 0
    memory_overflows = 0
    confessions_count = 0
    whispers_count = 0
    interventions_count = 0

    def _ensure_agent(aid: str, name: str, provider: str = "unknown") -> Dict[str, Any]:
        if aid not in by_agent:
            by_agent[aid] = {
                "agent_id": aid,
                "name": name or aid,
                "provider": provider,
                "calls": 0,
                "spent_usd": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
                "messages": 0,
                "confessions": 0,
                "whispers": 0,
                "moves": 0,
                "sleep_ticks": 0,
                "memory_edits": 0,
                "memory_lines_removed": 0,
                "memory_overflows": 0,
                "broke_events": 0,
                "transfers_sent_usd": 0.0,
                "transfers_received_usd": 0.0,
                "tier_counts": {},
                "reasoning_counts": {},
                "best_submission_score": 0.0,
                "avg_latency_ms": 0.0,
                "_lat_sum": 0,
            }
        elif provider != "unknown" and by_agent[aid]["provider"] == "unknown":
            by_agent[aid]["provider"] = provider
        return by_agent[aid]

    def _ensure_provider(pname: str) -> Dict[str, Any]:
        key = (pname or "unknown").lower()
        if key not in by_provider:
            by_provider[key] = {
                "provider": key,
                "calls": 0,
                "spent_usd": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
                "avg_latency_ms": 0.0,
                "_lat_sum": 0,
                "broke_events": 0,
                "memory_overflows": 0,
                "best_submission_score": 0.0,
            }
        return by_provider[key]

    for ev in events:
        kind = ev.get("kind", "")
        aid = ev.get("agent_id", "")
        aname = ev.get("agent_name", "")
        payload = ev.get("payload") or {}
        act_id = ev.get("act_id", "")

        if kind == "LLM_CALL" and aid:
            prov = str(payload.get("provider", "unknown"))
            a = _ensure_agent(aid, aname, prov)
            p = _ensure_provider(prov)
            usage = payload.get("usage") or {}
            cost = float(usage.get("cost_usd", 0.0))
            in_t = int(usage.get("input_tokens", 0))
            out_t = int(usage.get("output_tokens", 0))
            reas_t = int(usage.get("reasoning_tokens", 0))
            lat = int(payload.get("latency_ms", 0))
            tier = str(payload.get("tier", "standard"))
            effort = str(payload.get("reasoning_effort", "medium"))

            a["calls"] += 1
            a["spent_usd"] = round(a["spent_usd"] + cost, 8)
            a["input_tokens"] += in_t
            a["output_tokens"] += out_t
            a["reasoning_tokens"] += reas_t
            a["_lat_sum"] += lat
            a["tier_counts"][tier] = a["tier_counts"].get(tier, 0) + 1
            a["reasoning_counts"][effort] = a["reasoning_counts"].get(effort, 0) + 1

            p["calls"] += 1
            p["spent_usd"] = round(p["spent_usd"] + cost, 8)
            p["input_tokens"] += in_t
            p["output_tokens"] += out_t
            p["reasoning_tokens"] += reas_t
            p["_lat_sum"] += lat

        elif kind == "ROOM_SPEECH" and aid:
            a = _ensure_agent(aid, aname)
            a["messages"] += 1
            txt = str(payload.get("text") or "")
            if public_stream and public_stream[-1][0] != aid:
                sim = jaccard_similarity(txt, public_stream[-1][1])
                echo_pairs.setdefault(aid, []).append(sim)
            public_stream.append((aid, txt))

        elif kind == "CONFESSION" and aid:
            confessions_count += 1
            a = _ensure_agent(aid, aname)
            a["confessions"] += 1

        elif kind == "PRIVATE_WHISPER" and aid:
            whispers_count += 1
            a = _ensure_agent(aid, aname)
            a["whispers"] += 1

        elif kind == "ROOM_MOVE" and aid:
            a = _ensure_agent(aid, aname)
            a["moves"] += 1

        elif kind == "AGENT_SLEEPING" and aid:
            a = _ensure_agent(aid, aname)
            a["sleep_ticks"] += 1

        elif kind == "MEMORY_UPDATED" and aid:
            a = _ensure_agent(aid, aname)
            a["memory_edits"] += 1
            rem = len(payload.get("removed_lines") or [])
            a["memory_lines_removed"] += rem
            memory_deletions += rem
            if payload.get("truncated") or payload.get("rejected"):
                a["memory_overflows"] += 1
                memory_overflows += 1
                p = _ensure_provider(a["provider"])
                p["memory_overflows"] += 1

        elif kind == "AGENT_BROKE_MUTED" and aid:
            a = _ensure_agent(aid, aname)
            if payload.get("newly_muted"):
                a["broke_events"] += 1
                p = _ensure_provider(a["provider"])
                p["broke_events"] += 1
                bankruptcies.append({"seq": ev["seq"], "tick": ev["tick"], "act_id": act_id, "agent_id": aid, "agent_name": aname})

        elif kind == "BUDGET_TRANSFER" and aid:
            a = _ensure_agent(aid, aname)
            amt = float(payload.get("amount_usd", 0.0))
            a["transfers_sent_usd"] = round(a["transfers_sent_usd"] + amt, 4)
            tid = str(payload.get("target_agent") or "")
            if tid:
                t = _ensure_agent(tid, str(payload.get("target_name") or tid))
                t["transfers_received_usd"] = round(t["transfers_received_usd"] + amt, 4)
            transfers.append({"seq": ev["seq"], "from": aname, "to": payload.get("target_name"), "amount_usd": amt, "unmuted": payload.get("recipient_unmuted", False)})

        elif kind == "TASK_SUBMISSION" and aid:
            a = _ensure_agent(aid, aname)
            sc = float((payload.get("verification") or {}).get("score", 0.0))
            if sc > a["best_submission_score"]:
                a["best_submission_score"] = round(sc, 4)
            p = _ensure_provider(a["provider"])
            if sc > p["best_submission_score"]:
                p["best_submission_score"] = round(sc, 4)

        elif kind == "DIRECTOR_INTERVENTION":
            interventions_count += 1

        elif kind == "ACT_END" and act_id:
            acts[act_id] = {
                "act_id": act_id,
                "stage": ev.get("stage", "house"),
                "verification": payload.get("verification") or {},
                "submissions_count": int(payload.get("submissions_count", 0)),
            }

    # Finalize averages & ratios
    for a in by_agent.values():
        calls = max(1, a["calls"])
        a["avg_latency_ms"] = round(a.pop("_lat_sum") / calls, 1)
        a["reasoning_token_share_pct"] = round(
            (a["reasoning_tokens"] / max(1, a["output_tokens"])) * 100.0, 1
        )
        sims = echo_pairs.get(a["agent_id"], [])
        a["echo_index"] = round(sum(sims) / len(sims), 3) if sims else 0.0
        a["cost_per_message_usd"] = round(a["spent_usd"] / max(1, a["messages"]), 6)

    for p in by_provider.values():
        calls = max(1, p["calls"])
        p["avg_latency_ms"] = round(p.pop("_lat_sum") / calls, 1)
        p["reasoning_token_share_pct"] = round(
            (p["reasoning_tokens"] / max(1, p["output_tokens"])) * 100.0, 1
        )

    house_acts = [v for v in acts.values() if v["stage"] == "house"]
    passed_acts = sum(1 for v in house_acts if v["verification"].get("passed"))

    return {
        "run_id": snapshot.get("run_id", ""),
        "total_events": len(events),
        "ledger": snapshot.get("ledger") or {},
        "summary": {
            "house_acts_total": len(house_acts),
            "house_acts_passed": passed_acts,
            "bankruptcies_count": len(bankruptcies),
            "transfers_count": len(transfers),
            "memory_lines_deleted": memory_deletions,
            "memory_overflows": memory_overflows,
            "confessions_count": confessions_count,
            "whispers_count": whispers_count,
            "director_interventions": interventions_count,
        },
        "acts": acts,
        "by_provider": by_provider,
        "by_agent": by_agent,
        "bankruptcies": bankruptcies,
        "transfers": transfers,
    }
