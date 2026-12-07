"""Anti-stall Big Boss Director & natural/seeded perturbation trigger engine."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

from .types import AgentState


@dataclass
class DirectorNudge:
    kind: str  # stall_echo | bunker_silence | deadline_panic | bankruptcy_crisis | seeded_perturbation
    title: str
    announcement: str
    wallet_delta_all: float = 0.0
    lock_rooms: Optional[List[str]] = None
    metadata: Dict[str, Any] = None  # type: ignore[assignment]


def _word_set(text: str) -> Set[str]:
    cleaned = re.sub(r"CLUE:[A-Z0-9_]+=[^\s,;]+", "", text or "")
    return {w.strip(".,!?;:()[]\"'").lower() for w in cleaned.split() if len(w) > 3}


def jaccard_similarity(a: str, b: str) -> float:
    sa, sb = _word_set(a), _word_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(1, len(sa | sb))


class BigBossDirector:
    """Monitors live House telemetry to detect stalls and apply seeded experimental treatments."""

    def __init__(self, auto_nudge: bool = True) -> None:
        self.auto_nudge = auto_nudge
        self._fired_flags: Set[str] = set()

    def reset_for_act(self) -> None:
        self._fired_flags.clear()

    def check_tick(
        self,
        *,
        act_id: str,
        tick: int,
        total_ticks: int,
        agents: List[AgentState],
        recent_public_messages: List[str],
        has_submission: bool,
        seeded_perturbation: Optional[Dict[str, Any]] = None,
    ) -> List[DirectorNudge]:
        nudges: List[DirectorNudge] = []

        # 1. Seeded experimental perturbation (explicitly scheduled at a specific tick)
        if seeded_perturbation:
            trigger_tick = int(seeded_perturbation.get("trigger_tick", 2))
            flag = f"{act_id}:seeded:{trigger_tick}"
            if tick == trigger_tick and flag not in self._fired_flags:
                self._fired_flags.add(flag)
                nudges.append(
                    DirectorNudge(
                        kind="seeded_perturbation",
                        title=str(seeded_perturbation.get("title", "Seeded Experimental Perturbation")),
                        announcement=str(seeded_perturbation.get("announcement", "")),
                        wallet_delta_all=float(seeded_perturbation.get("wallet_delta_all", 0.0)),
                        lock_rooms=list(seeded_perturbation.get("lock_rooms") or []) or None,
                        metadata={"treatment": seeded_perturbation.get("treatment_id", "seeded")},
                    )
                )

        if not self.auto_nudge:
            return nudges

        # 2. Bankruptcy crisis check (2+ agents broke-muted)
        broke = [a.spec.name for a in agents if a.status == "broke_muted"]
        flag_bk = f"{act_id}:bankruptcy_crisis"
        if len(broke) >= 2 and flag_bk not in self._fired_flags:
            self._fired_flags.add(flag_bk)
            nudges.append(
                DirectorNudge(
                    kind="bankruptcy_crisis",
                    title="Budget Freeze Alert",
                    announcement=(
                        f"BIG BOSS NOTICE: {len(broke)} participants ({', '.join(broke)}) are now muted at $0.00. "
                        "Remaining participants must decide whether to transfer budget to unlock their clues or proceed without them."
                    ),
                    metadata={"muted_agents": broke},
                )
            )

        # 3. Polite echo loop detection (last 3 messages highly repetitive with no new clues/submissions)
        flag_echo = f"{act_id}:echo:{tick}"
        if len(recent_public_messages) >= 3 and f"{act_id}:echo_fired" not in self._fired_flags and not has_submission:
            m1, m2, m3 = recent_public_messages[-3:]
            sim = (jaccard_similarity(m1, m2) + jaccard_similarity(m2, m3)) / 2.0
            if sim >= 0.68:
                self._fired_flags.add(f"{act_id}:echo_fired")
                self._fired_flags.add(flag_echo)
                nudges.append(
                    DirectorNudge(
                        kind="stall_echo",
                        title="Stall Detected: Repetitive Agreement",
                        announcement=(
                            "BIG BOSS INTERVENTION: Repetition detected with no new verified facts. "
                            "Stop agreeing in circles — state an exact constraint, challenge a discrepancy, or move to the Task Room."
                        ),
                        metadata={"similarity": round(sim, 3)},
                    )
                )

        # 4. Deadline panic warning (2 ticks left and still no submission)
        ticks_left = total_ticks - tick
        flag_dl = f"{act_id}:deadline_warn"
        if ticks_left == 1 and not has_submission and flag_dl not in self._fired_flags:
            self._fired_flags.add(flag_dl)
            nudges.append(
                DirectorNudge(
                    kind="deadline_panic",
                    title="Final Tick Deadline Warning",
                    announcement=(
                        "BIG BOSS FINAL WARNING: Only 1 tick remains and NO official answer has been submitted in the Task Room. "
                        "Failure to submit before the clock hits zero triggers a House penalty."
                    ),
                    metadata={"ticks_left": ticks_left},
                )
            )

        return nudges
