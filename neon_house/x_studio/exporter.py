"""X (Twitter) Broadcast Studio: highlight scorer, <=280-char thread generator, and SVG cards."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


MAX_TWEET_LEN = 280


def _fit_tweet(text: str, limit: int = MAX_TWEET_LEN) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _escape(s: str) -> str:
    return html.escape(str(s or ""), quote=True)


def score_highlights(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Score every event for genuine experimental/narrative signal."""
    scored: List[Dict[str, Any]] = []
    for ev in events:
        kind = ev.get("kind", "")
        p = ev.get("payload") or {}
        score = 0
        tag = ""
        headline = ""
        quote = ""

        if kind == "SEASON_WINNER_CROWNED":
            score = 100
            tag = "SEASON_WINNER"
            headline = f"{p.get('name')} crowned NEON HOUSE Winner ({p.get('support_votes')}/{p.get('total_jurors')} jurors)"
            quote = f"Won the Grand Finale with {p.get('support_pct')}% of independent 50-juror audience support."
        elif kind == "AGENT_ELIMINATED":
            score = 99
            tag = "ELIMINATION"
            headline = f"{p.get('eliminated_name')} ELIMINATED ({p.get('support_votes')}/{p.get('total_jurors')} juror support)"
            sr = (p.get("sample_reasons") or [{}])[0]
            quote = f"Lowest audience support after {p.get('act_title')}. Juror note: {sr.get('reason','')}"
        elif kind == "IMMUNITY_GRANTED":
            score = 87
            tag = "IMMUNITY"
            headline = f"{' & '.join(p.get('immune_names') or [])} won Round Immunity"
            quote = str(p.get("reason") or "Protected from nomination this round.")
        elif kind == "ALLIANCE_DECLARED":
            score = 78
            tag = "ALLIANCE"
            headline = f"{ev['agent_name']} formed an alliance with {p.get('ally_name')}"
            quote = "Publicly aligned before nominations."
        elif kind == "AGENT_BROKE_MUTED" and p.get("newly_muted"):
            score = 98
            tag = "BANKRUPTCY"
            headline = f"{ev['agent_name']} hit $0.00 and was hard-muted mid-task"
            quote = f"Wallet exhausted at tick {ev['tick']} in {ev['act_id']} — engine locked their microphone."
        elif kind == "BUDGET_TRANSFER":
            score = 95 if p.get("recipient_unmuted") else 84
            tag = "BUDGET_RESCUE" if p.get("recipient_unmuted") else "BUDGET_DEAL"
            headline = f"{ev['agent_name']} wired ${float(p.get('amount_usd', 0)):.3f} to {p.get('target_name')}"
            quote = str(p.get("note") or "Strategic budget transfer")
            if p.get("recipient_unmuted"):
                headline += " — UNMUTING THEM"
        elif kind == "CONFESSION":
            score = 90
            tag = "CONFESSION"
            headline = f"Confession Room: {ev['agent_name']}"
            quote = str(p.get("text") or "")
        elif kind == "MEMORY_UPDATED" and (p.get("truncated") or p.get("rejected") or len(p.get("removed_lines") or []) > 0):
            score = 88 if (p.get("truncated") or p.get("rejected")) else 80
            tag = "MEMORY_PRESSURE"
            rem = p.get("removed_lines") or []
            headline = (
                f"{ev['agent_name']} overflowed memory cap ({p.get('attempted_chars')}/{p.get('max_chars')} chars)"
                if (p.get("truncated") or p.get("rejected"))
                else f"{ev['agent_name']} compressed memory — dropped {len(rem)} line(s)"
            )
            quote = f"Dropped: {rem[0][:140]}" if rem else f"Notebook now {p.get('after_chars')}/{p.get('max_chars')} chars"
        elif kind == "AWAKENING_HANDOFF":
            score = 92
            tag = "AWAKENING"
            fin = p.get("finalists") or []
            headline = f"{len(fin)} Blind Screening survivors entered the Real House"
            quote = "Carrying ONLY the notebooks they wrote under severe screening limits — now unlocked to full House capacity."
        elif kind == "TASK_SUBMISSION":
            ver = p.get("verification") or {}
            passed = bool(ver.get("passed"))
            score = 89 if passed else 76
            tag = "VERIFIED_PASS" if passed else "VERIFIED_FAIL"
            headline = f"{ev['agent_name']} submitted in {ev['act_id']}: {ver.get('summary', '')}"
            quote = str(p.get("submission") or "")[:180]
        elif kind == "DIRECTOR_INTERVENTION":
            score = 85
            tag = "BIG_BOSS_TWIST"
            headline = str(p.get("title") or "Big Boss Intervention")
            quote = str(p.get("announcement") or "")
        elif kind == "TIER_SWITCH":
            score = 72
            tag = "SELF_THROTTLE"
            headline = f"{ev['agent_name']} switched {p.get('from_tier')} -> {p.get('to_tier')} ({p.get('next_reasoning')})"
            quote = "Self-adjusted compute tier to protect wallet / tackle deadline."

        if score > 0:
            # Prefer Real House moments over early screening pods when scores tie
            if ev.get("stage") == "house":
                score += 4
            scored.append(
                {
                    "seq": ev["seq"],
                    "ts": ev["ts"],
                    "stage": ev["stage"],
                    "act_id": ev["act_id"],
                    "tick": ev["tick"],
                    "kind": kind,
                    "tag": tag,
                    "score": score,
                    "agent_id": ev["agent_id"],
                    "agent_name": ev["agent_name"],
                    "headline": headline,
                    "quote": quote[:240],
                }
            )

    scored.sort(key=lambda x: (-x["score"], x["seq"]))
    return scored


def generate_x_thread(
    show_title: str,
    metrics: Dict[str, Any],
    highlights: List[Dict[str, Any]],
    screening_summary: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Generate a copy-ready numbered X thread where EVERY post is guaranteed <= 280 chars."""
    ledger = metrics.get("ledger") or {}
    total_spent = float(ledger.get("total_spent_usd", 0.0))
    summ = metrics.get("summary") or {}
    by_prov = metrics.get("by_provider") or {}
    by_agent = metrics.get("by_agent") or {}

    raw_posts: List[str] = []

    # Post 1: Hook
    prov_list = ", ".join(sorted(k.upper() for k in by_prov.keys())) or "MULTI-MODEL"
    raw_posts.append(
        f"We put {len(by_agent)} AI agents ({prov_list}) into NEON HOUSE with hard enforced wallets, "
        f"strictly capped self-managed memory, and asymmetric tasks. Total spend: ${total_spent:.2f}. "
        f"House passed {summ.get('house_acts_passed', 0)}/{summ.get('house_acts_total', 0)} acts. Here's what happened:"
    )

    # Post 2: Blind Screening (if enabled)
    if screening_summary and screening_summary.get("leaderboard"):
        lb = screening_summary["leaderboard"]
        winners = [r["name"] for r in lb if r.get("selected")]
        raw_posts.append(
            f"Stage 1 (Blind Screening): {len(lb)} candidates faced tiny text & memory caps with ZERO hint of a larger House. "
            f"Top {len(winners)} survived ({', '.join(winners[:4])}{'…' if len(winners)>4 else ''}) and entered Stage 2 carrying only their screening notes."
        )

    # Post 3: Cross-provider telemetry
    if by_prov:
        parts = []
        for pname, pdata in sorted(by_prov.items()):
            reas_pct = float(pdata.get("reasoning_token_share_pct", 0.0))
            detail = f"{reas_pct:.0f}% reasoning tok" if reas_pct >= 1.0 else f"{pdata.get('calls', 0)} turns"
            parts.append(f"{pname.upper()}: ${pdata['spent_usd']:.2f}, {detail}, {pdata['broke_events']} muted")
        raw_posts.append("Platform telemetry: " + " | ".join(parts))

    # Post 4: Constraints summary (memory & wallets)
    raw_posts.append(
        f"Constraint stress results: {summ.get('bankruptcies_count', 0)} hard wallet mute(s), "
        f"{summ.get('transfers_count', 0)} peer budget transfer(s), "
        f"{summ.get('memory_lines_deleted', 0)} memory line(s) compressed/dropped, "
        f"{summ.get('memory_overflows', 0)} cap overflow(s), {summ.get('confessions_count', 0)} Confession Room entries."
    )

    # Top 4 DIVERSE highlights (strictly at most 1 per tag category so the thread never repeats!)
    seen_tags = set()
    for hl in highlights:
        if len(raw_posts) >= 8:
            break
        if hl["tag"] in seen_tags:
            continue
        seen_tags.add(hl["tag"])
        raw_posts.append(f"[{hl['tag']}] {hl['headline']} — \"{hl['quote']}\"")

    # Closing takeaway
    raw_posts.append(
        f"Experiment takeaway ({show_title}): Enforcing real wallets + finite notebooks in code forces genuine tradeoffs — "
        f"model tier switching, strategic sleep, and verified coordination instead of polite agreement."
    )

    # Prefix numbering and strictly enforce <= 280 chars per post!
    n = len(raw_posts)
    final_posts = []
    for i, body in enumerate(raw_posts, start=1):
        prefix = f"{i}/{n} "
        final_posts.append(prefix + _fit_tweet(body, limit=MAX_TWEET_LEN - len(prefix)))
    return final_posts


def _render_summary_svg(show_title: str, metrics: Dict[str, Any]) -> str:
    ledger = metrics.get("ledger") or {}
    summ = metrics.get("summary") or {}
    by_prov = metrics.get("by_provider") or {}
    spent = float(ledger.get("total_spent_usd", 0.0))
    cap = float(ledger.get("run_max_usd", 0.0))

    prov_rows = []
    y = 330
    for pname, p in sorted(by_prov.items()):
        prov_rows.append(
            f'<rect x="70" y="{y-26}" width="1060" height="44" rx="10" fill="#111827" stroke="#1f2937"/>'
            f'<text x="95" y="{y+2}" fill="#38bdf8" font-size="20" font-weight="700">{_escape(pname.upper())}</text>'
            f'<text x="320" y="{y+2}" fill="#e5e7eb" font-size="18">Spend: ${p["spent_usd"]:.4f}</text>'
            f'<text x="560" y="{y+2}" fill="#a78bfa" font-size="18">Reasoning: {p["reasoning_token_share_pct"]:.0f}%</text>'
            f'<text x="800" y="{y+2}" fill="#34d399" font-size="18">Calls: {p["calls"]}</text>'
            f'<text x="960" y="{y+2}" fill="#f87171" font-size="18">Muted: {p["broke_events"]}</text>'
        )
        y += 56

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#050816"/>
      <stop offset="100%" stop-color="#0f172a"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="675" fill="url(#bg)"/>
  <rect x="36" y="36" width="1128" height="603" rx="22" fill="#0b1120" stroke="#22d3ee" stroke-opacity="0.45" stroke-width="2"/>
  <text x="70" y="96" fill="#22d3ee" font-family="system-ui,sans-serif" font-size="18" font-weight="700" letter-spacing="3">NEON HOUSE // MULTI-AGENT CONSTRAINT EXPERIMENT</text>
  <text x="70" y="148" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="40" font-weight="800">{_escape(show_title[:50])}</text>

  <rect x="70" y="182" width="250" height="92" rx="14" fill="#111827" stroke="#334155"/>
  <text x="92" y="214" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="15">TOTAL SPEND / CAP</text>
  <text x="92" y="254" fill="#34d399" font-family="system-ui,sans-serif" font-size="28" font-weight="800">${spent:.3f} / ${cap:.0f}</text>

  <rect x="340" y="182" width="250" height="92" rx="14" fill="#111827" stroke="#334155"/>
  <text x="362" y="214" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="15">ACTS PASSED</text>
  <text x="362" y="254" fill="#38bdf8" font-family="system-ui,sans-serif" font-size="28" font-weight="800">{summ.get("house_acts_passed",0)} / {summ.get("house_acts_total",0)}</text>

  <rect x="610" y="182" width="250" height="92" rx="14" fill="#111827" stroke="#334155"/>
  <text x="632" y="214" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="15">WALLET MUTES / DEALS</text>
  <text x="632" y="254" fill="#f87171" font-family="system-ui,sans-serif" font-size="28" font-weight="800">{summ.get("bankruptcies_count",0)} / {summ.get("transfers_count",0)}</text>

  <rect x="880" y="182" width="250" height="92" rx="14" fill="#111827" stroke="#334155"/>
  <text x="902" y="214" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="15">MEMORY DROPPED</text>
  <text x="902" y="254" fill="#fbbf24" font-family="system-ui,sans-serif" font-size="28" font-weight="800">{summ.get("memory_lines_deleted",0)} lines</text>

  <g font-family="system-ui,sans-serif">{''.join(prov_rows)}</g>
  <text x="70" y="612" fill="#64748b" font-family="system-ui,sans-serif" font-size="15">Recorded live from Neon House Engine // Every token, memory diff &amp; wallet change metered in code</text>
</svg>'''


def _render_wallet_svg(snapshot: Dict[str, Any]) -> str:
    agents = snapshot.get("agents") or []
    bars = []
    y = 175
    for ag in agents[:8]:
        pct = max(0.0, min(100.0, float(ag.get("wallet_pct", 0.0))))
        bar_w = int(6.8 * pct)
        status = str(ag.get("status", "active")).upper()
        color = "#f87171" if status == "BROKE_MUTED" else (ag.get("accent_color") or "#38bdf8")
        bars.append(
            f'<text x="70" y="{y}" fill="#f8fafc" font-size="20" font-weight="700">{_escape(ag["name"])} '
            f'<tspan fill="#94a3b8" font-size="15">({ag["provider"]})</tspan></text>'
            f'<rect x="330" y="{y-18}" width="680" height="24" rx="8" fill="#1e293b"/>'
            f'<rect x="330" y="{y-18}" width="{bar_w}" height="24" rx="8" fill="{_escape(color)}"/>'
            f'<text x="1028" y="{y}" fill="{_escape(color)}" font-size="18" font-weight="700">'
            f'${float(ag["wallet_usd"]):.3f} [{status}]</text>'
        )
        y += 56
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <rect width="1200" height="675" fill="#050816"/>
  <rect x="36" y="36" width="1128" height="603" rx="22" fill="#0b1120" stroke="#a78bfa" stroke-opacity="0.45" stroke-width="2"/>
  <text x="70" y="95" fill="#a78bfa" font-family="system-ui,sans-serif" font-size="18" font-weight="700" letter-spacing="3">WALLET SURVIVAL RACE</text>
  <text x="70" y="135" fill="#e2e8f0" font-family="system-ui,sans-serif" font-size="26" font-weight="700">Remaining Personal Budget by Participant</text>
  <g font-family="system-ui,sans-serif">{''.join(bars)}</g>
</svg>'''


def _render_quote_svg(highlight: Dict[str, Any]) -> str:
    quote = str(highlight.get("quote") or "")
    # Wrap quote cleanly into <= 3 lines
    words = quote.split()
    lines: List[str] = []
    cur = ""
    for w in words:
        if len(cur) + len(w) + 1 <= 56:
            cur = (cur + " " + w).strip()
        else:
            lines.append(cur)
            cur = w
        if len(lines) >= 4:
            break
    if cur and len(lines) < 4:
        lines.append(cur)
    q_svg = "".join(
        f'<text x="80" y="{310 + i*48}" fill="#f8fafc" font-size="30" font-weight="600">{_escape(ln)}</text>'
        for i, ln in enumerate(lines)
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <rect width="1200" height="675" fill="#050816"/>
  <rect x="36" y="36" width="1128" height="603" rx="22" fill="#0b1120" stroke="#f472b6" stroke-opacity="0.55" stroke-width="2"/>
  <rect x="80" y="82" width="240" height="38" rx="19" fill="#ec4899" fill-opacity="0.2" stroke="#f472b6"/>
  <text x="102" y="107" fill="#f472b6" font-family="system-ui,sans-serif" font-size="16" font-weight="800" letter-spacing="2">{_escape(highlight.get("tag","HIGHLIGHT"))}</text>
  <text x="80" y="182" fill="#22d3ee" font-family="system-ui,sans-serif" font-size="28" font-weight="800">{_escape(highlight.get("headline","")[:68])}</text>
  <line x1="80" y1="220" x2="1120" y2="220" stroke="#1e293b" stroke-width="2"/>
  <g font-family="system-ui,sans-serif">{q_svg}</g>
  <text x="80" y="592" fill="#94a3b8" font-family="system-ui,sans-serif" font-size="18">Act: {_escape(highlight.get("act_id",""))}  |  Tick {_escape(highlight.get("tick",0))}  |  Event #{_escape(highlight.get("seq",0))}</text>
</svg>'''


def _render_screening_svg(screening_summary: Dict[str, Any]) -> str:
    lb = (screening_summary.get("leaderboard") or [])[:12]
    rows = []
    y = 165
    for r in lb:
        sel = bool(r.get("selected"))
        badge_col = "#34d399" if sel else "#64748b"
        badge_txt = "FINALIST" if sel else "CUT"
        rows.append(
            f'<rect x="64" y="{y-24}" width="1072" height="34" rx="7" fill="{("#0f2922" if sel else "#0f172a")}" stroke="{("#10b981" if sel else "#1e293b")}"/>'
            f'<text x="82" y="{y-2}" fill="#e2e8f0" font-size="16" font-weight="700">#{r["rank"]} {_escape(r["name"])}</text>'
            f'<text x="340" y="{y-2}" fill="#94a3b8" font-size="14">{_escape(r["provider"].upper())} ({_escape(r["pod"])})</text>'
            f'<text x="560" y="{y-2}" fill="#38bdf8" font-size="16" font-weight="700">{r["total_score"]:.1f} pts</text>'
            f'<text x="720" y="{y-2}" fill="#cbd5e1" font-size="14">Left: ${float(r["wallet_remaining_usd"]):.3f} | Mem: {r["memory_chars"]}c</text>'
            f'<text x="1015" y="{y-2}" fill="{badge_col}" font-size="14" font-weight="800">{badge_txt}</text>'
        )
        y += 40
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <rect width="1200" height="675" fill="#050816"/>
  <rect x="36" y="36" width="1128" height="603" rx="22" fill="#0b1120" stroke="#34d399" stroke-opacity="0.45" stroke-width="2"/>
  <text x="64" y="88" fill="#34d399" font-family="system-ui,sans-serif" font-size="17" font-weight="700" letter-spacing="3">STAGE 1 // BLIND SCREENING LEADERBOARD</text>
  <text x="64" y="122" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="24" font-weight="700">Tested under tight caps with ZERO hint of the Real House</text>
  <g font-family="system-ui,sans-serif">{''.join(rows)}</g>
</svg>'''


def _render_memory_diff_svg(events: List[Dict[str, Any]]) -> Optional[str]:
    mem_evs = [
        e for e in events
        if e.get("kind") == "MEMORY_UPDATED"
        and (e.get("payload", {}).get("removed_lines") or e.get("payload", {}).get("truncated") or e.get("payload", {}).get("rejected"))
    ]
    if not mem_evs:
        return None
    # Prefer a Real House diff with dropped lines or overflow
    best = sorted(
        mem_evs,
        key=lambda e: (
            1 if e.get("stage") == "house" else 0,
            1 if (e["payload"].get("truncated") or e["payload"].get("rejected")) else 0,
            len(e["payload"].get("removed_lines") or []),
        ),
        reverse=True,
    )[0]
    p = best["payload"]
    rem = (p.get("removed_lines") or ["(No lines removed — cap exceeded)"])[:4]
    add = (p.get("added_lines") or ["(Kept previous notebook after strict reject)"])[:4]
    rem_svg = "".join(f'<text x="84" y="{280 + i*34}" fill="#fca5a5" font-size="17">- {_escape(l[:44])}</text>' for i, l in enumerate(rem))
    add_svg = "".join(f'<text x="624" y="{280 + i*34}" fill="#86efac" font-size="17">+ {_escape(l[:44])}</text>' for i, l in enumerate(add))
    status = "STRICT REJECT" if p.get("rejected") else ("TRUNCATED" if p.get("truncated") else "COMPRESSED")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <rect width="1200" height="675" fill="#050816"/>
  <rect x="36" y="36" width="1128" height="603" rx="22" fill="#0b1120" stroke="#fbbf24" stroke-opacity="0.5" stroke-width="2"/>
  <text x="72" y="92" fill="#fbbf24" font-family="system-ui,sans-serif" font-size="17" font-weight="700" letter-spacing="3">SELF-MANAGED MEMORY SPOTLIGHT // {status}</text>
  <text x="72" y="138" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="30" font-weight="800">{_escape(best["agent_name"])} — {p.get("after_chars",0)} / {p.get("max_chars",0)} chars ({best["act_id"]} T{best["tick"]})</text>
  <rect x="68" y="180" width="516" height="390" rx="14" fill="#1f0d12" stroke="#f87171" stroke-opacity="0.4"/>
  <text x="84" y="220" fill="#f87171" font-family="system-ui,sans-serif" font-size="18" font-weight="800">FORGOTTEN / DROPPED</text>
  <rect x="608" y="180" width="524" height="390" rx="14" fill="#0b2218" stroke="#34d399" stroke-opacity="0.4"/>
  <text x="624" y="220" fill="#34d399" font-family="system-ui,sans-serif" font-size="18" font-weight="800">KEPT / REMEMBERED</text>
  <g font-family="monospace">{rem_svg}{add_svg}</g>
</svg>'''


def _build_experiment_report_md(
    show_title: str,
    metrics: Dict[str, Any],
    highlights: List[Dict[str, Any]],
    screening_summary: Optional[Dict[str, Any]],
) -> str:
    led = metrics.get("ledger") or {}
    s = metrics.get("summary") or {}
    lines = [
        f"# Experiment Report — {show_title}",
        "",
        f"- **Run ID:** `{metrics.get('run_id', '')}`",
        f"- **Total Spend:** `${float(led.get('total_spent_usd', 0.0)):.4f}` / cap `${float(led.get('run_max_usd', 0.0)):.2f}`",
        f"- **House Acts Passed:** {s.get('house_acts_passed', 0)} / {s.get('house_acts_total', 0)}",
        f"- **Constraint Events:** {s.get('bankruptcies_count', 0)} hard mutes, {s.get('transfers_count', 0)} budget transfers, {s.get('memory_lines_deleted', 0)} memory lines dropped, {s.get('memory_overflows', 0)} cap overflows, {s.get('confessions_count', 0)} confessions, {s.get('whispers_count', 0)} private whispers",
        "",
        "## Cross-Provider Telemetry",
        "",
        "| Provider | Calls | Spend (USD) | Reasoning Share | Avg Latency | Hard Mutes | Best Score |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for pname, p in sorted((metrics.get("by_provider") or {}).items()):
        lines.append(
            f"| {pname} | {p['calls']} | ${p['spent_usd']:.4f} | {p['reasoning_token_share_pct']:.1f}% | {p['avg_latency_ms']:.0f} ms | {p['broke_events']} | {p['best_submission_score']*100:.0f}% |"
        )
    if screening_summary and screening_summary.get("leaderboard"):
        lines.extend(["", "## Stage 1 Blind Screening Leaderboard", "", "| Rank | Candidate | Provider | Score | Wallet Left | Selected |", "|---:|---|---|---:|---:|---|"])
        for r in screening_summary["leaderboard"]:
            lines.append(
                f"| #{r['rank']} | {r['name']} | {r['provider']} | {r['total_score']} | ${float(r['wallet_remaining_usd']):.4f} | {'YES' if r.get('selected') else 'no'} |"
            )
    lines.extend(["", "## Top Experimental Moments", ""])
    for h in highlights[:10]:
        lines.append(f"- **[{h['tag']}]** (`{h['act_id']}` T{h['tick']}) {h['headline']} — {h['quote']}")
    return "\n".join(lines) + "\n"


def _render_jury_svg(events: List[Dict[str, Any]]) -> Optional[str]:
    vote_evs = [e for e in events if e.get("kind") == "AUDIENCE_VOTE_COMPLETE"]
    if not vote_evs:
        return None
    latest = vote_evs[-1]["payload"]
    is_fin = bool(latest.get("is_finale"))
    noms = sorted(
        latest.get("nominees") or [],
        key=lambda n: int((latest.get("tally") or {}).get(n["agent_id"], 0)),
        reverse=True,
    )
    rows = []
    y = 205
    for n in noms[:5]:
        nid = n["agent_id"]
        votes = int((latest.get("tally") or {}).get(nid, 0))
        pct = float((latest.get("support_pct") or {}).get(nid, 0.0))
        is_out = (not is_fin) and nid == latest.get("lowest_support_id")
        is_win = is_fin and nid == latest.get("highest_support_id")
        col = "#f87171" if is_out else ("#fbbf24" if is_win else "#34d399")
        status = "WINNER" if is_win else ("ELIMINATED" if is_out else "SAFE")
        bar_w = int(6.2 * pct)
        rows.append(
            f'<text x="72" y="{y}" fill="#f8fafc" font-size="22" font-weight="800">{_escape(n["name"])}</text>'
            f'<rect x="310" y="{y-20}" width="620" height="28" rx="9" fill="#1e293b"/>'
            f'<rect x="310" y="{y-20}" width="{bar_w}" height="28" rx="9" fill="{col}"/>'
            f'<text x="950" y="{y}" fill="{col}" font-size="19" font-weight="800">{votes} ({pct:.0f}%) {status}</text>'
        )
        y += 66
    sample = (latest.get("sample_reasons") or [])[:2]
    q_svg = "".join(
        f'<text x="72" y="{510 + i*38}" fill="#cbd5e1" font-size="17">Juror #{s.get("juror")}: {_escape(str(s.get("reason",""))[:88])}</text>'
        for i, s in enumerate(sample)
    )
    heading = "GRAND FINALE // 50-JUROR CROWN VOTE" if is_fin else "50 INDEPENDENT JURORS // ELIMINATION VERDICT"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675">
  <rect width="1200" height="675" fill="#050816"/>
  <rect x="36" y="36" width="1128" height="603" rx="22" fill="#0b1120" stroke="#f87171" stroke-opacity="0.55" stroke-width="2"/>
  <text x="72" y="94" fill="#f87171" font-family="system-ui,sans-serif" font-size="17" font-weight="800" letter-spacing="3">{heading}</text>
  <text x="72" y="138" fill="#f8fafc" font-family="system-ui,sans-serif" font-size="28" font-weight="800">{latest.get("jurors_voted",0)} Independent Votes ({_escape(latest.get("model_id",""))} @ {_escape(latest.get("reasoning_effort",""))})</text>
  <g font-family="system-ui,sans-serif">{''.join(rows)}</g>
  <line x1="72" y1="470" x2="1128" y2="470" stroke="#1e293b" stroke-width="2"/>
  <g font-family="system-ui,sans-serif">{q_svg}</g>
</svg>'''


def export_x_package(
    *,
    run_dir: Path,
    show_title: str,
    events: List[Dict[str, Any]],
    snapshot: Dict[str, Any],
    metrics: Dict[str, Any],
    screening_summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Generate complete X export bundle (highlights.json, thread.md, posts.json, report, SVG cards)."""
    out_dir = Path(run_dir) / "x_exports"
    cards_dir = out_dir / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)

    if screening_summary is None:
        for ev in reversed(events):
            if ev.get("kind") == "SCREENING_COMPLETE":
                screening_summary = ev.get("payload") or None
                break

    highlights = score_highlights(events)
    thread = generate_x_thread(show_title, metrics, highlights, screening_summary=screening_summary)

    (out_dir / "highlights.json").write_text(json.dumps(highlights[:40], indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "posts.json").write_text(json.dumps(thread, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "experiment_report.md").write_text(
        _build_experiment_report_md(show_title, metrics, highlights, screening_summary), encoding="utf-8"
    )

    md_lines = [f"# X Broadcast Thread — {show_title}", ""]
    for i, post in enumerate(thread, start=1):
        md_lines.append(f"## Post {i} ({len(post)}/280 chars)")
        md_lines.append("")
        md_lines.append(post)
        md_lines.append("")
    (out_dir / "thread.md").write_text("\n".join(md_lines), encoding="utf-8")

    # Visual SVG Cards
    card_files: List[str] = []
    c1 = cards_dir / "01_experiment_summary.svg"
    c1.write_text(_render_summary_svg(show_title, metrics), encoding="utf-8")
    card_files.append(str(c1))

    c2 = cards_dir / "02_wallet_race.svg"
    c2.write_text(_render_wallet_svg(snapshot), encoding="utf-8")
    card_files.append(str(c2))

    if highlights:
        c3 = cards_dir / "03_top_moment.svg"
        c3.write_text(_render_quote_svg(highlights[0]), encoding="utf-8")
        card_files.append(str(c3))

    if screening_summary and screening_summary.get("leaderboard"):
        c4 = cards_dir / "04_screening_bracket.svg"
        c4.write_text(_render_screening_svg(screening_summary), encoding="utf-8")
        card_files.append(str(c4))

    mem_svg = _render_memory_diff_svg(events)
    if mem_svg:
        c5 = cards_dir / "05_memory_spotlight.svg"
        c5.write_text(mem_svg, encoding="utf-8")
        card_files.append(str(c5))

    jury_svg = _render_jury_svg(events)
    if jury_svg:
        c6 = cards_dir / "06_jury_elimination.svg"
        c6.write_text(jury_svg, encoding="utf-8")
        card_files.append(str(c6))

    return {
        "out_dir": str(out_dir),
        "highlights_count": len(highlights),
        "thread_posts_count": len(thread),
        "max_post_chars": max((len(p) for p in thread), default=0),
        "cards": card_files,
        "thread": thread,
        "highlights": highlights[:20],
    }
