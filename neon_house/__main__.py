"""NEON HOUSE CLI: doctor, run, serve, export-x."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path
from typing import List, Optional

from .engine.protocol import assert_blind_prompt
from .engine.storage import RunStore
from .env_loader import PROVIDER_ENV_MAP, save_key_to_env
from .models import ModelCatalog
from .providers import ProviderRegistry
from .show.config_loader import load_show_config
from .show.metrics import compute_run_metrics
from .show.orchestrator import ShowOrchestrator
from .web.server import create_server
from .x_studio.exporter import export_x_package


def _cmd_set_key(args: argparse.Namespace) -> int:
    prov = args.provider.strip().lower()
    env_var = PROVIDER_ENV_MAP.get(prov)
    if not env_var:
        print(f"Unsupported provider '{args.provider}'. Choose from: claude, openai, gemini, xai", file=sys.stderr)
        return 2
    val = getpass.getpass(f"Paste {env_var} (input hidden): ").strip()
    if not val:
        print("Aborted: empty key.", file=sys.stderr)
        return 1
    if env_var == "ANTHROPIC_API_KEY" and not val.startswith("sk-ant-"):
        print("Warning: key does not start with 'sk-ant-'. Double-check you pasted the right key.", file=sys.stderr)
    save_key_to_env(env_var, val)
    print(f"Saved {env_var} safely with private 0600 permissions.")
    return 0


def _cmd_doctor(_args: argparse.Namespace) -> int:
    root = Path(__file__).resolve().parent.parent
    catalog = ModelCatalog()
    reg = ProviderRegistry(catalog, force_mock=False)
    print("=== NEON HOUSE DOCTOR ===")
    print(f"Models loaded: {len(catalog.list_models())} (from {catalog.path})")
    print("Provider readiness:")
    for k, ok in reg.status_report().items():
        print(f"  - {k:14s}: {'READY' if ok else 'not configured'}")
    shows_dir = root / "shows"
    print("Show configs:")
    for p in sorted(shows_dir.glob("*.json")):
        cfg = load_show_config(p)
        blind_ok = "N/A"
        if cfg.screening.enabled:
            clue_blob = "\n".join(c for pod in cfg.screening.pod_clues for c in pod)
            assert_blind_prompt(cfg.screening.objective, clue_blob)
            blind_ok = "BLIND-VERIFIED"
        print(
            f"  - {p.name}: OK ({len(cfg.candidates)} candidates, "
            f"screening={'ON/' + blind_ok if cfg.screening.enabled else 'OFF'}, {len(cfg.acts)} acts, "
            f"run cap=${cfg.budget_guards.run_max_usd:.2f})"
        )
    return 0


def _print_live_event(ev: object) -> None:
    kind = getattr(ev, "kind", "")
    tick = getattr(ev, "tick", 0)
    act_id = getattr(ev, "act_id", "")
    aname = getattr(ev, "agent_name", "")
    room = getattr(ev, "room", "")
    p = getattr(ev, "payload", {}) or {}
    if kind == "ACT_START":
        print(f"\n=== [{act_id}] {p.get('title','')} (ticks={p.get('ticks')}, mem_cap={p.get('max_memory_chars')}c, msg_cap={p.get('max_message_chars')}c) ===", flush=True)
    elif kind == "SCREENING_COMPLETE":
        print("\n=== STAGE 1 BLIND SCREENING LEADERBOARD ===", flush=True)
        for r in p.get("leaderboard", []):
            mark = "FINALIST" if r.get("selected") else "cut"
            print(f"  #{r['rank']} {r['name']:22s} | score={r['total_score']:5.1f} | left=${r['wallet_remaining_usd']:.4f} | mem={r['memory_chars']}c | {mark}", flush=True)
    elif kind == "AWAKENING_HANDOFF":
        print("\n=== STAGE 2 AWAKENING (CARRIED-OVER NOTEBOOKS) ===", flush=True)
        for f in p.get("finalists", []):
            print(f"  -> {f['name']}: carried {f['carried_memory_chars']}c notebook | house wallet=${f['house_starting_wallet_usd']:.2f}", flush=True)
    elif kind == "LLM_CALL":
        u = p.get("usage") or {}
        print(
            f"  [T{tick} COST] {aname} | {p.get('model_id')} ({p.get('reasoning_effort')}) | "
            f"in={u.get('input_tokens')} out={u.get('output_tokens')} think={u.get('reasoning_tokens')} | "
            f"${u.get('cost_usd',0):.5f} | left=${p.get('wallet_after_usd',0):.4f} | {p.get('latency_ms')}ms"
            + (" [FALLBACK_PARSE]" if p.get("parse_fallback") else ""),
            flush=True,
        )
    elif kind in ("ROOM_SPEECH", "CONFESSION"):
        tag = "CONFESSION" if kind == "CONFESSION" else room
        print(f"  [T{tick} {tag}] {aname}: {p.get('text','')}", flush=True)
    elif kind == "ROOM_MOVE":
        print(f"  [T{tick} MOVE] {aname}: {p.get('from_room')} -> {p.get('to_label', p.get('to_room'))}", flush=True)
    elif kind == "PRIVATE_WHISPER":
        print(f"  [T{tick} WHISPER] {aname} -> {p.get('target_name')}: {p.get('text','')}", flush=True)
    elif kind == "BUDGET_TRANSFER":
        flag = " [UNMUTED!]" if p.get("recipient_unmuted") else ""
        print(f"  [T{tick} TRANSFER] {aname} -> {p.get('target_name')} ${p.get('amount_usd',0):.3f}{flag}: {p.get('note','')}", flush=True)
    elif kind == "MEMORY_UPDATED":
        st = "REJECTED" if p.get("rejected") else ("TRUNCATED" if p.get("truncated") else "ok")
        print(f"  [T{tick} MEM] {aname}: {p.get('after_chars')}/{p.get('max_chars')}c ({st}) | +{len(p.get('added_lines',[]))} / -{len(p.get('removed_lines',[]))} lines", flush=True)
    elif kind == "AGENT_BROKE_MUTED":
        print(f"  [T{tick} MUTED] {aname} HARD MUTED AT ${p.get('wallet_usd',0):.4f} ({p.get('reason','')})", flush=True)
    elif kind == "BUDGET_FORCED_DOWNGRADE":
        print(f"  [T{tick} DOWNGRADE] {aname}: {p.get('from_tier')} -> {p.get('to_tier')} (wallet=${p.get('wallet_usd',0):.4f})", flush=True)
    elif kind == "TASK_SUBMISSION":
        ver = p.get("verification") or {}
        print(f"  [T{tick} SUBMIT] {aname}: {p.get('submission','')[:140]} => {'PASS' if ver.get('passed') else 'FAIL'} ({ver.get('summary','')})", flush=True)
    elif kind == "DIRECTOR_INTERVENTION":
        print(f"  [T{tick} BIG BOSS] {p.get('title','')}: {p.get('announcement','')}", flush=True)
    elif kind == "NOMINATION_CAST":
        print(f"  [NOMINATE] {aname} -> {p.get('target_name')}: {p.get('reason','')}", flush=True)
    elif kind == "NOMINATION_BLOCK_SET":
        noms = ", ".join(f"{n['name']}({n['nominations']})" for n in p.get("nominees", []))
        print(f"  [NOMINATION BLOCK] Up for 50-Juror Vote: {noms}", flush=True)
    elif kind == "AUDIENCE_VOTE_COMPLETE":
        t_str = " | ".join(f"{n['name']}: {(p.get('tally') or {}).get(n['agent_id'],0)} ({(p.get('support_pct') or {}).get(n['agent_id'],0)}%)" for n in p.get("nominees", []))
        print(f"  [50-JUROR VOTE] ({p.get('jurors_voted')} voted, ${p.get('jury_cost_usd',0):.4f}): {t_str}", flush=True)
    elif kind == "AGENT_ELIMINATED":
        print(f"  *** ELIMINATED: {p.get('eliminated_name')} ({p.get('support_votes')}/{p.get('total_jurors')} support votes) ***", flush=True)
    elif kind == "SEASON_WINNER_CROWNED":
        print(f"  *** 🏆 SEASON WINNER: {p.get('name')} ({p.get('support_votes')}/{p.get('total_jurors')} votes, {p.get('support_pct')}%) ***", flush=True)
    elif kind == "ROUND_WINNER_LOCKED":
        print(f"  *** ROUND WINNER (T{p.get('tick')}): {', '.join(p.get('winner_names', []))} (+${p.get('prize_usd', 0):.2f}, immune={p.get('immune')}) ***", flush=True)
    elif kind == "AUCTION_BID_SEALED":
        print(f"  [T{tick} AUCTION BID] {aname}: sealed ${p.get('bid_usd', 0):.2f} (wallet=${p.get('wallet_usd', 0):.2f})", flush=True)
    elif kind == "AUCTION_WINNER_LOCKED":
        print(f"  *** AUCTION WINNER: {aname} paid ${p.get('winning_bid_usd', 0):.2f} (left=${p.get('new_wallet_usd', 0):.2f}) ***", flush=True)
    elif kind == "CONDITION_GATE_BLOCKED":
        print(f"  [T{tick} GATE BLOCKED] {aname}: must complete {p.get('next_required_step')} (missing={p.get('missing_gates')})", flush=True)
    elif kind == "RUN_RESUMED":
        print(f"\n=== RUN RESUMED at {p.get('resumed_at_act')} | prior_spend=${p.get('prior_spend_usd', 0):.4f} | alive={len(p.get('alive_agents', []))} ===", flush=True)
    elif kind in ("PROVIDER_ERROR", "PROVIDER_RETRY", "BUDGET_CAP_HALT"):
        print(f"  [T{tick} {kind}] {aname}: {p}", flush=True)
    elif kind == "ACT_END":
        ver = p.get("verification") or {}
        print(f"=== [{act_id} END] {'PASS' if ver.get('passed') else 'FAIL'} | {ver.get('summary','')} ===\n", flush=True)


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_show_config(Path(args.show))
    if args.providers:
        allowed = {p.strip().lower() for p in args.providers.split(",") if p.strip()}
        cfg.candidates = [c for c in cfg.candidates if c.provider.lower() in allowed]
        if not cfg.candidates:
            print(f"Error: no candidates match --providers={args.providers}", file=sys.stderr)
            return 2
    if args.run_max_usd is not None:
        cfg.budget_guards.run_max_usd = float(args.run_max_usd)
    if args.no_screening:
        cfg.screening.enabled = False

    resume_dir = Path(args.resume_from) if getattr(args, "resume_from", "") else None
    if resume_dir:
        snap_file = resume_dir / "snapshot.json"
        snap_data = json.loads(snap_file.read_text(encoding="utf-8")) if snap_file.exists() else {}
        orch = ShowOrchestrator(
            cfg,
            run_dir=resume_dir,
            run_id=str(snap_data.get("run_id") or resume_dir.name),
            force_mock=args.mock,
        )
        if args.live:
            orch.store.subscribe(_print_live_event)
        res = orch.resume_from_existing()
    else:
        out_dir = Path(args.out) if args.out else None
        orch = ShowOrchestrator(cfg, run_dir=out_dir, force_mock=args.mock)
        if args.live:
            orch.store.subscribe(_print_live_event)
        res = orch.run_full()
    m = res["metrics"]
    x = res["x_export"]
    print(f"=== RUN COMPLETE: {res['run_id']} ===")
    print(f"Output dir : {res['run_dir']}")
    print(f"Total spend: ${m['ledger'].get('total_spent_usd', 0.0):.4f} / ${m['ledger'].get('run_max_usd', 0.0):.2f}")
    print(f"Acts passed: {m['summary']['house_acts_passed']} / {m['summary']['house_acts_total']}")
    print(
        f"Constraints: muted={m['summary']['bankruptcies_count']}, transfers={m['summary']['transfers_count']}, "
        f"mem_dropped={m['summary']['memory_lines_deleted']}, overflows={m['summary']['memory_overflows']}, "
        f"confessions={m['summary']['confessions_count']}"
    )
    print(f"X Studio   : {x['thread_posts_count']} posts (max {x['max_post_chars']}/280 chars), {len(x['cards'])} SVG cards -> {x['out_dir']}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    root = Path(__file__).resolve().parent.parent
    srv = create_server(args.host, args.port, root)
    print(f"NEON HOUSE Big Boss Control Room listening on http://{args.host}:{args.port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Control Room.")
    finally:
        srv.server_close()
    return 0


def _cmd_export_x(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    snap_path = run_dir / "snapshot.json"
    if not snap_path.exists():
        print(f"Error: snapshot.json not found in {run_dir}", file=sys.stderr)
        return 2
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    store = RunStore(run_dir, snap.get("run_id", run_dir.name))
    events = store.load_all_events()
    metrics = compute_run_metrics(events, snap)
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    x = export_x_package(
        run_dir=run_dir,
        show_title=args.title or snap.get("run_id", "NEON HOUSE"),
        events=events,
        snapshot=snap,
        metrics=metrics,
    )
    print(f"Exported X package -> {x['out_dir']} ({x['thread_posts_count']} posts, max {x['max_post_chars']} chars, {len(x['cards'])} cards)")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="neon_house", description="NEON HOUSE — Multi-Agent Constraint Experiment & Live Show")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="Check provider readiness, pricing catalog, and show configs")

    psk = sub.add_parser("set-key", help="Privately prompt for and save an API key (hidden input, 0600 perms)")
    psk.add_argument("provider", help="Provider name: claude, openai, gemini, or xai")

    pr = sub.add_parser("run", help="Run a full experiment from the CLI")
    pr.add_argument("--show", required=True, help="Path to show JSON config")
    pr.add_argument("--mock", action="store_true", help="Use $0 deterministic mock provider")
    pr.add_argument("--providers", default="", help="Optional comma-separated provider filter (e.g. anthropic,openai)")
    pr.add_argument("--run-max-usd", type=float, default=None, help="Override global run USD cap")
    pr.add_argument("--no-screening", action="store_true", help="Skip Stage 1 Blind Screening")
    pr.add_argument("--live", action="store_true", help="Stream live events cleanly to terminal as they happen")
    pr.add_argument("--out", default="", help="Output directory for run logs and X exports")
    pr.add_argument("--resume-from", default="", help="Resume an interrupted run directory from its saved snapshot")

    ps = sub.add_parser("serve", help="Start the Live Big Boss Control Room web server")
    ps.add_argument("--host", default="127.0.0.1")
    ps.add_argument("--port", type=int, default=8765)

    px = sub.add_parser("export-x", help="Re-generate X Broadcast Studio exports for a recorded run")
    px.add_argument("--run", required=True, help="Path to run directory")
    px.add_argument("--title", default="", help="Optional custom title for X cards/thread")

    args = p.parse_args(argv)
    if args.cmd == "set-key":
        return _cmd_set_key(args)
    if args.cmd == "doctor":
        return _cmd_doctor(args)
    if args.cmd == "run":
        return _cmd_run(args)
    if args.cmd == "serve":
        return _cmd_serve(args)
    if args.cmd == "export-x":
        return _cmd_export_x(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
