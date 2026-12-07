"""Self-managed capped memory enforcement with full line/character diffs."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any, Dict, List

from .types import AgentState


@dataclass
class MemoryDiff:
    agent_id: str
    before_chars: int
    after_chars: int
    max_chars: int
    added_lines: List[str] = field(default_factory=list)
    removed_lines: List[str] = field(default_factory=list)
    truncated: bool = False
    rejected: bool = False
    attempted_chars: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "before_chars": self.before_chars,
            "after_chars": self.after_chars,
            "max_chars": self.max_chars,
            "attempted_chars": self.attempted_chars,
            "added_lines": self.added_lines[:15],
            "removed_lines": self.removed_lines[:15],
            "truncated": self.truncated,
            "rejected": self.rejected,
            "fill_pct": round((self.after_chars / max(1, self.max_chars)) * 100.0, 1),
        }


class MemoryManager:
    """Enforces strict notebook character caps and computes diffs on every edit."""

    @staticmethod
    def apply_update(
        agent: AgentState,
        proposed_memory: str,
        *,
        policy: str = "truncate_and_warn",
    ) -> MemoryDiff:
        old_text = agent.memory or ""
        new_text = (proposed_memory or "").strip()
        cap = max(64, int(agent.max_memory_chars))
        attempted = len(new_text)

        if attempted > cap:
            agent.memory_overflows += 1
            if policy == "strict_reject":
                agent.warnings.append(
                    f"MEMORY_OVERFLOW_REJECTED: Your notebook update was {attempted} chars (limit {cap}). "
                    "Previous notebook kept unchanged; compress before saving."
                )
                return MemoryDiff(
                    agent_id=agent.spec.agent_id,
                    before_chars=len(old_text),
                    after_chars=len(old_text),
                    max_chars=cap,
                    attempted_chars=attempted,
                    rejected=True,
                )
            # Default: hard truncate + explicit warning in next turn's HUD
            new_text = new_text[:cap]
            agent.warnings.append(
                f"MEMORY_TRUNCATED: Your update ({attempted} chars) exceeded the {cap}-char limit and was cut off. "
                "Compress your notebook intentionally so critical facts are not lost."
            )
            truncated = True
        else:
            truncated = False

        old_lines = [ln.strip() for ln in old_text.splitlines() if ln.strip()]
        new_lines = [ln.strip() for ln in new_text.splitlines() if ln.strip()]
        added: List[str] = []
        removed: List[str] = []
        for line in difflib.ndiff(old_lines, new_lines):
            if line.startswith("+ "):
                added.append(line[2:])
            elif line.startswith("- "):
                removed.append(line[2:])

        agent.memory = new_text
        agent.memory_edits += 1

        return MemoryDiff(
            agent_id=agent.spec.agent_id,
            before_chars=len(old_text),
            after_chars=len(new_text),
            max_chars=cap,
            attempted_chars=attempted,
            added_lines=added,
            removed_lines=removed,
            truncated=truncated,
            rejected=False,
        )
