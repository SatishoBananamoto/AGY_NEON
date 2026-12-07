"""Zero-dependency HTTP Control Room server with live Big Boss controls and X Studio API."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from ..models import ModelCatalog
from ..providers import ProviderRegistry
from ..show.config_loader import load_show_config
from ..show.orchestrator import ShowOrchestrator
from .static_ui import CONTROL_ROOM_HTML


class ControlRoomState:
    """Thread-safe controller holding the active ShowOrchestrator and background worker thread."""

    def __init__(self, project_root: Path) -> None:
        self.project_root = Path(project_root)
        self.shows_dir = self.project_root / "shows"
        self.runs_dir = self.project_root / "runs"
        self.catalog = ModelCatalog()
        self.orch: Optional[ShowOrchestrator] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self.last_error: str = ""

    def list_shows(self) -> List[str]:
        if not self.shows_dir.exists():
            return []
        return sorted(f"shows/{p.name}" for p in self.shows_dir.glob("*.json"))

    def start_run(
        self,
        *,
        show_path: str,
        mock: bool = True,
        providers_filter: Optional[List[str]] = None,
        run_max_usd: Optional[float] = None,
        pause_after_screening: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            if self.orch and self.orch.active_runner and self.orch.active_runner.status == "running":
                return {"ok": False, "error": "A run is already active. Stop it before starting a new one."}

            resolved = (self.project_root / show_path).resolve()
            if not resolved.exists():
                return {"ok": False, "error": f"Show config not found: {show_path}"}

            cfg = load_show_config(resolved)
            if providers_filter:
                allowed = {p.lower() for p in providers_filter}
                cfg.candidates = [c for c in cfg.candidates if c.provider.lower() in allowed]
                if not cfg.candidates:
                    return {"ok": False, "error": f"No candidates match provider filter: {providers_filter}"}
            if run_max_usd is not None and run_max_usd > 0:
                cfg.budget_guards.run_max_usd = float(run_max_usd)

            self.last_error = ""
            orch = ShowOrchestrator(cfg, force_mock=mock)
            self.orch = orch

            def _worker() -> None:
                try:
                    if cfg.screening.enabled:
                        orch.run_screening()
                        if pause_after_screening:
                            return
                        orch.promote_finalists()
                    else:
                        orch.promote_finalists()
                    orch.run_house(start_paused=False)
                except Exception as exc:
                    self.last_error = str(exc)

            self._thread = threading.Thread(target=_worker, name="neon-house-run", daemon=True)
            self._thread.start()
            return {"ok": True, "run_id": orch.run_id, "phase": orch.phase}

    def promote_and_launch_house(self, finalist_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        with self._lock:
            if not self.orch:
                return {"ok": False, "error": "No active show"}
            if self.orch.phase not in ("awaiting_finalist_approval", "ready"):
                return {"ok": False, "error": f"Cannot promote in phase '{self.orch.phase}'"}
            orch = self.orch
            orch.promote_finalists(override_finalist_ids=finalist_ids)

            def _house_worker() -> None:
                try:
                    orch.run_house(start_paused=False)
                except Exception as exc:
                    self.last_error = str(exc)

            self._thread = threading.Thread(target=_house_worker, name="neon-house-stage2", daemon=True)
            self._thread.start()
            return {"ok": True, "finalists": [a.spec.agent_id for a in orch.house_agents]}

    def snapshot_payload(self) -> Dict[str, Any]:
        with self._lock:
            if not self.orch:
                return {"phase": "idle", "show_title": "NEON HOUSE", "snapshot": None, "screening": None, "last_error": self.last_error}
            snap = (
                self.orch.active_runner.state_snapshot()
                if self.orch.active_runner
                else {
                    "run_id": self.orch.run_id,
                    "stage": self.orch.phase,
                    "status": self.orch.phase,
                    "act_id": "",
                    "act_title": self.orch.phase,
                    "tick": 0,
                    "total_ticks": 0,
                    "ledger": self.orch.ledger.snapshot(),
                    "agents": [a.snapshot() for a in self.orch.house_agents],
                    "rooms": {},
                    "whiteboard": [],
                    "announcements": [],
                    "verifications": {},
                }
            )
            return {
                "run_id": self.orch.run_id,
                "phase": self.orch.phase,
                "show_title": self.orch.config.title,
                "snapshot": snap,
                "screening": self.orch.screening_result,
                "last_error": self.last_error,
            }


def create_server(host: str, port: int, project_root: Path, *, initial_state: Optional[ControlRoomState] = None) -> ThreadingHTTPServer:
    state = initial_state or ControlRoomState(project_root)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output quiet unless debugging
            return

        def _send_json(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                return {}

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path == "/":
                body = CONTROL_ROOM_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/meta":
                reg = ProviderRegistry(state.catalog, force_mock=False)
                self._send_json({"shows": state.list_shows(), "providers": reg.status_report()})
                return

            if path == "/api/state":
                self._send_json(state.snapshot_payload())
                return

            if path == "/api/events":
                if not state.orch:
                    self._send_json({"events": []})
                    return
                since = int((qs.get("since") or ["0"])[0])
                evs = state.orch.store.list_events(since_seq=since, limit=1000)
                self._send_json({"events": evs})
                return

            if path == "/api/jury":
                if not state.orch:
                    self._send_json({"rounds": []})
                    return
                bdir = state.orch.run_dir / "jury_ballots"
                rounds = []
                if bdir.exists():
                    for p in sorted(bdir.glob("*_ballots.json")):
                        try:
                            data = json.loads(p.read_text(encoding="utf-8"))
                            # Keep payload light for polling (trim full 50 ballots to summary + sample reasons)
                            rounds.append({k: v for k, v in data.items() if k != "ballots"})
                        except Exception:
                            pass
                self._send_json({"rounds": rounds})
                return

            if path == "/api/x/data":
                if not state.orch:
                    self._send_json({"thread": [], "highlights": [], "card_names": []})
                    return
                xdir = state.orch.run_dir / "x_exports"
                posts = json.loads((xdir / "posts.json").read_text(encoding="utf-8")) if (xdir / "posts.json").exists() else []
                hls = json.loads((xdir / "highlights.json").read_text(encoding="utf-8")) if (xdir / "highlights.json").exists() else []
                cards = sorted(p.name for p in (xdir / "cards").glob("*.svg")) if (xdir / "cards").exists() else []
                self._send_json({"thread": posts, "highlights": hls, "card_names": cards})
                return

            if path.startswith("/api/x/card/"):
                if not state.orch:
                    self._send_json({"error": "no run"}, status=404)
                    return
                name = Path(path.split("/api/x/card/", 1)[1]).name
                card_path = state.orch.run_dir / "x_exports" / "cards" / name
                if not card_path.exists() or card_path.suffix != ".svg":
                    self._send_json({"error": "card not found"}, status=404)
                    return
                body = card_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self._send_json({"error": "not found"}, status=404)

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            body = self._read_json()

            if path == "/api/run/start":
                res = state.start_run(
                    show_path=str(body.get("show") or "shows/quick_pilot.json"),
                    mock=bool(body.get("mock", True)),
                    providers_filter=list(body.get("providers") or []) or None,
                    run_max_usd=body.get("run_max_usd"),
                    pause_after_screening=bool(body.get("pause_after_screening", True)),
                )
                self._send_json(res, status=200 if res.get("ok") else 400)
                return

            if path == "/api/screening/promote":
                res = state.promote_and_launch_house(finalist_ids=body.get("finalist_ids"))
                self._send_json(res, status=200 if res.get("ok") else 400)
                return

            if path == "/api/x/export":
                if not state.orch:
                    self._send_json({"ok": False, "error": "No active run"}, status=400)
                    return
                res = state.orch.finalize_exports()
                self._send_json({"ok": True, "x_export": res["x_export"]})
                return

            runner = state.orch.active_runner if state.orch else None
            if not runner:
                self._send_json({"ok": False, "error": "No active House runner"}, status=400)
                return

            if path == "/api/control/pause":
                runner.pause()
                self._send_json({"ok": True, "status": runner.status})
                return
            if path == "/api/control/resume":
                runner.resume()
                self._send_json({"ok": True, "status": runner.status})
                return
            if path == "/api/control/step":
                runner.step_once()
                self._send_json({"ok": True, "status": runner.status})
                return
            if path == "/api/control/stop":
                runner.emergency_stop(str(body.get("reason") or "Stopped by Big Boss"))
                self._send_json({"ok": True, "status": runner.status})
                return
            if path == "/api/boss/announce":
                runner.inject_announcement(
                    str(body.get("text") or ""),
                    target_agent_id=body.get("target_agent_id") or None,
                )
                self._send_json({"ok": True})
                return
            if path == "/api/boss/wallet":
                res = runner.live_grant_or_fine(
                    str(body.get("agent_id") or ""),
                    float(body.get("delta_usd") or 0.0),
                    str(body.get("reason") or ""),
                )
                self._send_json(res, status=200 if res.get("ok") else 400)
                return
            if path == "/api/boss/confession":
                res = runner.summon_to_confession(
                    str(body.get("agent_id") or ""),
                    str(body.get("prompt") or ""),
                )
                self._send_json(res, status=200 if res.get("ok") else 400)
                return
            if path == "/api/boss/twist":
                twist = str(body.get("twist") or "")
                if twist == "energy_tax":
                    for aid in runner.agent_order:
                        if runner.agents[aid].status != "eliminated":
                            runner.live_grant_or_fine(aid, -0.05, "Live Energy Tax")
                    runner.inject_announcement("LIVE BIG BOSS TWIST: -$0.05 Energy Tax applied to all wallets.")
                elif twist == "lock_pod_a":
                    runner.set_room_lock("pod_a", True)
                    runner.inject_announcement("LIVE BIG BOSS TWIST: Private Pod A is now LOCKED.")
                elif twist == "unlock_pod_a":
                    runner.set_room_lock("pod_a", False)
                    runner.inject_announcement("LIVE BIG BOSS NOTICE: Private Pod A is now UNLOCKED.")
                self._send_json({"ok": True, "twist": twist})
                return

            self._send_json({"error": "not found"}, status=404)

    server = ThreadingHTTPServer((host, port), Handler)
    server.control_state = state  # type: ignore[attr-defined]
    return server
