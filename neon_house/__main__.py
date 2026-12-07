"""NEON HOUSE CLI: doctor, run, serve, export-x."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .engine.protocol import assert_blind_prompt
from .engine.storage import RunStore
from .models import ModelCatalog
from .providers import ProviderRegistry
from .show.config_loader import load_show_config
from .show.metrics import compute_run_metrics
from .show.orchestrator import ShowOrchestrator
from .web.server import create_server
from .x_studio.exporter import export_x_package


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

    out_dir = Path(args.out) if args.out else None
    orch = ShowOrchestrator(cfg, run_dir=out_dir, force_mock=args.mock)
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

    pr = sub.add_parser("run", help="Run a full experiment from the CLI")
    pr.add_argument("--show", required=True, help="Path to show JSON config")
    pr.add_argument("--mock", action="store_true", help="Use $0 deterministic mock provider")
    pr.add_argument("--providers", default="", help="Optional comma-separated provider filter (e.g. anthropic,openai)")
    pr.add_argument("--run-max-usd", type=float, default=None, help="Override global run USD cap")
    pr.add_argument("--no-screening", action="store_true", help="Skip Stage 1 Blind Screening")
    pr.add_argument("--out", default="", help="Output directory for run logs and X exports")

    ps = sub.add_parser("serve", help="Start the Live Big Boss Control Room web server")
    ps.add_argument("--host", default="127.0.0.1")
    ps.add_argument("--port", type=int, default=8765)

    px = sub.add_parser("export-x", help="Re-generate X Broadcast Studio exports for a recorded run")
    px.add_argument("--run", required=True, help="Path to run directory")
    px.add_argument("--title", default="", help="Optional custom title for X cards/thread")

    args = p.parse_args(argv)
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
