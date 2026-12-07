"""Crash-safe event recording to append-only JSONL + indexed SQLite."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .types import HouseEvent, utc_now_iso


class RunStore:
    """Persists every event to events.jsonl and state.sqlite, and notifies live subscribers."""

    def __init__(self, run_dir: Path, run_id: str) -> None:
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.events_path = self.run_dir / "events.jsonl"
        self.db_path = self.run_dir / "state.sqlite"
        self.snapshot_path = self.run_dir / "snapshot.json"
        self._lock = threading.RLock()
        self._seq = 0
        self._subscribers: List[Callable[[HouseEvent], None]] = []
        self._init_db()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS run_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    act_id TEXT NOT NULL,
                    tick INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    room TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);
                CREATE INDEX IF NOT EXISTS idx_events_agent ON events(agent_id);
                CREATE INDEX IF NOT EXISTS idx_events_room ON events(room);
                """
            )
            row = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()
            self._seq = int(row[0]) if row else 0
            conn.execute(
                "INSERT OR REPLACE INTO run_meta(key, value) VALUES (?, ?)",
                ("run_id", self.run_id),
            )
            conn.execute(
                "INSERT OR IGNORE INTO run_meta(key, value) VALUES (?, ?)",
                ("created_at", utc_now_iso()),
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path), timeout=15.0)

    def set_meta(self, key: str, value: Any) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO run_meta(key, value) VALUES (?, ?)",
                    (key, json.dumps(value) if not isinstance(value, str) else value),
                )

    def subscribe(self, fn: Callable[[HouseEvent], None]) -> None:
        with self._lock:
            self._subscribers.append(fn)

    def unsubscribe(self, fn: Callable[[HouseEvent], None]) -> None:
        with self._lock:
            if fn in self._subscribers:
                self._subscribers.remove(fn)

    def emit(
        self,
        *,
        stage: str,
        act_id: str,
        tick: int,
        kind: str,
        room: str = "",
        agent_id: str = "",
        agent_name: str = "",
        payload: Optional[Dict[str, Any]] = None,
    ) -> HouseEvent:
        with self._lock:
            self._seq += 1
            ev = HouseEvent(
                seq=self._seq,
                ts=utc_now_iso(),
                stage=stage,
                act_id=act_id,
                tick=tick,
                kind=kind,
                room=room,
                agent_id=agent_id,
                agent_name=agent_name,
                payload=payload or {},
            )
            line = json.dumps(ev.to_dict(), ensure_ascii=False)
            with self.events_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO events(seq, ts, stage, act_id, tick, kind, room, agent_id, agent_name, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.seq,
                        ev.ts,
                        ev.stage,
                        ev.act_id,
                        ev.tick,
                        ev.kind,
                        ev.room,
                        ev.agent_id,
                        ev.agent_name,
                        json.dumps(ev.payload, ensure_ascii=False),
                    ),
                )
            subs = list(self._subscribers)

        for fn in subs:
            try:
                fn(ev)
            except Exception:
                pass
        return ev

    def save_snapshot(self, state: Dict[str, Any]) -> None:
        with self._lock:
            tmp = self.snapshot_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.snapshot_path)

    def list_events(
        self,
        *,
        since_seq: int = 0,
        limit: int = 500,
        kind: Optional[str] = None,
        room: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["seq > ?"]
        params: List[Any] = [int(since_seq)]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if room:
            clauses.append("room = ?")
            params.append(room)
        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        params.append(int(limit))
        sql = (
            "SELECT seq, ts, stage, act_id, tick, kind, room, agent_id, agent_name, payload_json "
            f"FROM events WHERE {' AND '.join(clauses)} ORDER BY seq ASC LIMIT ?"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "seq": r[0],
                    "ts": r[1],
                    "stage": r[2],
                    "act_id": r[3],
                    "tick": r[4],
                    "kind": r[5],
                    "room": r[6],
                    "agent_id": r[7],
                    "agent_name": r[8],
                    "payload": json.loads(r[9]),
                }
            )
        return out

    def load_all_events(self) -> List[Dict[str, Any]]:
        rows = self.list_events(since_seq=0, limit=100_000)
        if not rows and self.events_path.exists():
            out: List[Dict[str, Any]] = []
            for line in self.events_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    out.append(json.loads(line))
            return out
        return rows
