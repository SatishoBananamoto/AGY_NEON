"""End-to-end Show Orchestrator: Blind Screening -> Awakening -> Multi-Act Real House -> X Export."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..engine.budget import WalletLedger
from ..engine.runner import HouseRunner
from ..engine.storage import RunStore
from ..engine.types import AgentState
from ..models import ModelCatalog
from ..providers import ProviderRegistry
from ..x_studio.exporter import export_x_package
from .config_loader import ShowConfig
from .jury import EliminationCouncil
from .metrics import compute_run_metrics
from .screening import BlindScreeningArena


class ShowOrchestrator:
    """Coordinates an entire NEON HOUSE run with optional pause between Screening and Real House."""

    def __init__(
        self,
        config: ShowConfig,
        *,
        run_dir: Optional[Path] = None,
        run_id: Optional[str] = None,
        force_mock: bool = False,
        catalog_path: Optional[Path] = None,
    ) -> None:
        self.config = config
        self.run_id = run_id or f"{config.show_id}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        self.run_dir = Path(run_dir) if run_dir else (Path("runs") / self.run_id)
        self.catalog = ModelCatalog(catalog_path)
        self.providers = ProviderRegistry(self.catalog, force_mock=force_mock)
        self.ledger = WalletLedger(config.budget_guards)
        self.store = RunStore(self.run_dir, self.run_id)
        self.store.set_meta("show_title", config.title)
        self.store.set_meta("show_id", config.show_id)
        self.store.set_meta("force_mock", force_mock)

        self.screening_result: Optional[Dict[str, Any]] = None
        self.screening_arena: Optional[BlindScreeningArena] = None
        self.active_runner: Optional[HouseRunner] = None
        self.house_agents: List[AgentState] = []
        self.act_results: List[Dict[str, Any]] = []
        self.metrics: Dict[str, Any] = {}
        self.x_export: Dict[str, Any] = {}
        self.phase: str = "ready"  # ready | screening | awaiting_finalist_approval | house | completed
        self._lock = threading.RLock()

    def run_screening(self) -> Dict[str, Any]:
        if not self.config.screening.enabled:
            self.house_agents = self._build_direct_house_agents()
            return {"skipped": True, "finalist_ids": [a.spec.agent_id for a in self.house_agents]}

        self.phase = "screening"
        def _bind_pod_runner(r: HouseRunner) -> None:
            self.active_runner = r

        arena = BlindScreeningArena(
            store=self.store,
            catalog=self.catalog,
            providers=self.providers,
            ledger=self.ledger,
            screening_cfg=self.config.screening,
            candidates=self.config.candidates,
            tick_delay_s=self.config.tick_delay_s,
            on_pod_runner=_bind_pod_runner,
        )
        self.screening_arena = arena
        res = arena.run()
        self.screening_result = res
        self.phase = "awaiting_finalist_approval"
        return res

    def promote_finalists(self, override_finalist_ids: Optional[List[str]] = None) -> List[AgentState]:
        first_act_mem = self.config.acts[0].max_memory_chars if self.config.acts else 2400
        if self.screening_arena and self.config.screening.enabled:
            self.house_agents = self.screening_arena.promote_finalists(
                override_finalist_ids=override_finalist_ids,
                house_max_memory_chars=first_act_mem,
            )
        else:
            self.house_agents = self._build_direct_house_agents()
        return self.house_agents

    def _build_direct_house_agents(self) -> List[AgentState]:
        first_act_mem = self.config.acts[0].max_memory_chars if self.config.acts else 2400
        out = []
        for spec in self.config.candidates:
            tier = spec.resolve_tier(spec.default_tier)
            out.append(
                AgentState(
                    spec=spec,
                    room="living_room",
                    status="active",
                    memory="",
                    max_memory_chars=first_act_mem,
                    current_tier=spec.default_tier,
                    current_reasoning=tier.reasoning_effort,
                    wallet_usd=spec.starting_wallet_usd,
                    starting_wallet_usd=spec.starting_wallet_usd,
                    selected_for_house=True,
                )
            )
        return out

    def run_house(self, *, start_paused: bool = False) -> Dict[str, Any]:
        if not self.house_agents:
            self.promote_finalists()

        self.phase = "house"
        runner = HouseRunner(
            store=self.store,
            catalog=self.catalog,
            providers=self.providers,
            ledger=self.ledger,
            agents=self.house_agents,
            stage="house",
            auto_nudge=self.config.auto_nudge,
            tick_delay_s=self.config.tick_delay_s,
        )
        self.active_runner = runner
        self.act_results = []
        council = (
            EliminationCouncil(
                store=self.store,
                catalog=self.catalog,
                providers=self.providers,
                ledger=self.ledger,
                jury_cfg=self.config.jury,
            )
            if self.config.jury.enabled
            else None
        )

        for idx, act in enumerate(self.config.acts):
            alive = [a for a in self.house_agents if a.status != "eliminated"]
            if len(alive) <= 1:
                break
            res = runner.run_act(act, start_paused=(start_paused and idx == 0))
            if council and (act.run_elimination or act.is_finale) and res["status"] not in ("budget_halted", "stopped"):
                elim_res = council.run_round_elimination(runner, act)
                res["elimination"] = elim_res
            self.act_results.append(res)
            if res["status"] in ("budget_halted", "stopped"):
                break

        res_export = self.finalize_exports()
        self.phase = "completed"
        res_export["phase"] = self.phase
        return res_export

    def run_full(self, *, override_finalist_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        if self.config.screening.enabled:
            self.run_screening()
            self.promote_finalists(override_finalist_ids=override_finalist_ids)
        else:
            self.promote_finalists()
        return self.run_house(start_paused=False)

    def resume_from_existing(self, *, start_paused: bool = False) -> Dict[str, Any]:
        """Resume an interrupted House run from its existing snapshot.json + events.jsonl.

        Preserves append-only history, real wallets, memories, alliances, eliminations,
        and ledger spend, and continues cleanly from the first incomplete Act.
        """
        snap_path = self.run_dir / "snapshot.json"
        if not snap_path.exists():
            raise FileNotFoundError(f"Cannot resume: snapshot.json not found in {self.run_dir}")
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        events = self.store.load_all_events()

        # Restore ledger totals honestly so run/provider caps account for prior spend
        led = snap.get("ledger") or {}
        self.ledger.total_spent_usd = round(float(led.get("total_spent_usd", 0.0)), 8)
        self.ledger.provider_spent_usd = {
            str(k).lower(): round(float(v), 8)
            for k, v in (led.get("provider_spent_usd") or {}).items()
        }

        # Restore screening result if present in events
        for ev in events:
            if ev.get("kind") == "SCREENING_COMPLETE":
                self.screening_result = ev.get("payload") or None

        # Determine which Acts completed cleanly (act finished + elimination/finale if required)
        act_ended = {ev.get("act_id") for ev in events if ev.get("kind") == "ACT_END" and ev.get("act_id")}
        act_jury_done = {
            ev.get("act_id")
            for ev in events
            if ev.get("kind") in ("AUDIENCE_VOTE_COMPLETE", "AGENT_ELIMINATED", "SEASON_WINNER_CROWNED")
            and ev.get("act_id")
        }
        completed_act_ids: List[str] = []
        start_idx = 0
        for idx, act in enumerate(self.config.acts):
            needs_jury = bool(self.config.jury.enabled and (act.run_elimination or act.is_finale))
            done = (act.act_id in act_ended) and (not needs_jury or act.act_id in act_jury_done)
            if done:
                completed_act_ids.append(act.act_id)
                start_idx = idx + 1
            else:
                break

        # Restore House AgentState objects from snapshot
        spec_by_id = {c.agent_id: c for c in self.config.candidates}
        restored_agents: List[AgentState] = []
        for row in snap.get("agents") or []:
            aid = str(row.get("id") or row.get("agent_id") or "")
            spec = spec_by_id.get(aid)
            if not spec:
                continue
            status = str(row.get("status") or "active")
            tier_name = str(row.get("current_tier") or spec.default_tier)
            tier_obj = spec.resolve_tier(tier_name)
            st = AgentState(
                spec=spec,
                room="living_room" if status != "eliminated" else str(row.get("room") or "living_room"),
                status=status,
                immune=False,
                nominated=False,
                trust_ranking=list(row.get("trust_ranking") or []),
                ally_id=str(row.get("ally_id") or ""),
                nomination_target="",
                nomination_reason="",
                eliminated_reason=str(row.get("eliminated_reason") or ""),
                sleep_remaining=0,
                memory=str(row.get("memory") or ""),
                max_memory_chars=int(row.get("max_memory_chars") or 2400),
                current_tier=tier_name,
                current_reasoning=str(row.get("current_reasoning") or tier_obj.reasoning_effort),
                wallet_usd=float(row.get("wallet_usd", spec.starting_wallet_usd)),
                starting_wallet_usd=float(row.get("starting_wallet_usd", spec.starting_wallet_usd)),
                total_spent_usd=float(row.get("total_spent_usd", 0.0)),
                total_input_tokens=int(row.get("total_input_tokens", 0)),
                total_output_tokens=int(row.get("total_output_tokens", 0)),
                total_reasoning_tokens=int(row.get("total_reasoning_tokens", 0)),
                turns_taken=int(row.get("turns_taken", 0)),
                messages_sent=int(row.get("messages_sent", 0)),
                memory_edits=int(row.get("memory_edits", 0)),
                memory_overflows=int(row.get("memory_overflows", 0)),
                sleep_turns=int(row.get("sleep_turns", 0)),
                transfers_sent_usd=float(row.get("transfers_sent_usd", 0.0)),
                transfers_received_usd=float(row.get("transfers_received_usd", 0.0)),
                last_thought_summary=str(row.get("last_thought_summary") or ""),
                screening_score=float(row.get("screening_score", 0.0)),
                screening_pod=str(row.get("screening_pod") or ""),
                selected_for_house=bool(row.get("selected_for_house", True)),
                completed_gates=[],
            )
            restored_agents.append(st)

        if not restored_agents:
            raise RuntimeError(f"Cannot resume: no matching house agents found in {snap_path}")

        self.house_agents = restored_agents
        self.phase = "house"
        runner = HouseRunner(
            store=self.store,
            catalog=self.catalog,
            providers=self.providers,
            ledger=self.ledger,
            agents=self.house_agents,
            stage="house",
            auto_nudge=self.config.auto_nudge,
            tick_delay_s=self.config.tick_delay_s,
        )
        runner.eliminations = list(snap.get("eliminations") or [])
        runner.verifications = dict(snap.get("verifications") or {})
        runner.winner = snap.get("winner")
        self.active_runner = runner
        self.act_results = []

        council = (
            EliminationCouncil(
                store=self.store,
                catalog=self.catalog,
                providers=self.providers,
                ledger=self.ledger,
                jury_cfg=self.config.jury,
            )
            if self.config.jury.enabled
            else None
        )

        next_act_id = self.config.acts[start_idx].act_id if start_idx < len(self.config.acts) else "completed"
        self.store.emit(
            stage="house",
            act_id=next_act_id,
            tick=0,
            kind="RUN_RESUMED",
            payload={
                "resumed_at_act": next_act_id,
                "completed_acts": completed_act_ids,
                "prior_spend_usd": round(self.ledger.total_spent_usd, 6),
                "alive_agents": [a.spec.name for a in self.house_agents if a.status != "eliminated"],
                "note": "Broadcast resumed cleanly from saved snapshot after server restart; prior wallets, memories, and eliminations preserved.",
            },
        )

        for offset, act in enumerate(self.config.acts[start_idx:]):
            alive = [a for a in self.house_agents if a.status != "eliminated"]
            if len(alive) <= 1:
                break
            res = runner.run_act(act, start_paused=(start_paused and offset == 0))
            if council and (act.run_elimination or act.is_finale) and res["status"] not in ("budget_halted", "stopped"):
                elim_res = council.run_round_elimination(runner, act)
                res["elimination"] = elim_res
            self.act_results.append(res)
            if res["status"] in ("budget_halted", "stopped"):
                break

        res_export = self.finalize_exports()
        self.phase = "completed"
        res_export["phase"] = self.phase
        return res_export

    def finalize_exports(self) -> Dict[str, Any]:
        events = self.store.load_all_events()
        snap = self.active_runner.state_snapshot() if self.active_runner else {
            "run_id": self.run_id,
            "stage": self.phase,
            "ledger": self.ledger.snapshot(),
            "agents": [a.snapshot() for a in self.house_agents],
        }
        self.metrics = compute_run_metrics(events, snap)
        (self.run_dir / "metrics.json").write_text(
            json.dumps(self.metrics, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        self.x_export = export_x_package(
            run_dir=self.run_dir,
            show_title=self.config.title,
            events=events,
            snapshot=snap,
            metrics=self.metrics,
            screening_summary=self.screening_result,
        )
        return {
            "run_id": self.run_id,
            "run_dir": str(self.run_dir),
            "phase": self.phase,
            "screening": self.screening_result,
            "acts": self.act_results,
            "metrics": self.metrics,
            "x_export": self.x_export,
        }
