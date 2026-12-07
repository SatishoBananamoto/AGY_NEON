"""Strict real-dollar wallet ledger, provider ceilings, and global run kill-switch."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .types import AgentState, BudgetGuards


class BudgetCapExceeded(RuntimeError):
    """Raised when a global run cap or provider cap would be violated."""

    def __init__(self, scope: str, spent_usd: float, limit_usd: float) -> None:
        super().__init__(f"Hard budget cap reached for {scope}: spent ${spent_usd:.4f} / limit ${limit_usd:.4f}")
        self.scope = scope
        self.spent_usd = spent_usd
        self.limit_usd = limit_usd


@dataclass
class TransferResult:
    ok: bool
    reason: str
    amount_usd: float = 0.0
    sender_balance: float = 0.0
    recipient_balance: float = 0.0
    recipient_unmuted: bool = False


class WalletLedger:
    """Thread-safe enforcer for per-agent wallets, per-provider limits, and global run cap."""

    def __init__(self, guards: BudgetGuards) -> None:
        self.guards = guards
        self._lock = threading.RLock()
        self.total_spent_usd: float = 0.0
        self.provider_spent_usd: Dict[str, float] = {}

    def check_can_call(self, agent: AgentState, provider_name: str) -> Tuple[bool, str]:
        """Pre-flight hard check BEFORE calling any LLM provider.

        Raises BudgetCapExceeded if global run cap or provider cap is hit.
        Returns (False, 'broke_muted') if the individual agent has insufficient wallet.
        """
        with self._lock:
            if self.total_spent_usd >= self.guards.run_max_usd:
                raise BudgetCapExceeded("global_run", self.total_spent_usd, self.guards.run_max_usd)

            pkey = (provider_name or "mock").lower()
            if pkey in self.guards.provider_max_usd:
                plimit = float(self.guards.provider_max_usd[pkey])
                pspent = self.provider_spent_usd.get(pkey, 0.0)
                if pspent >= plimit:
                    raise BudgetCapExceeded(f"provider:{pkey}", pspent, plimit)

            if agent.wallet_usd < self.guards.min_call_reserve_usd:
                agent.status = "broke_muted"
                return False, "broke_muted"
            return True, "ok"

    def estimate_call_ceiling_usd(
        self,
        *,
        input_per_mtok: float,
        output_per_mtok: float,
        est_input_tokens: int,
        max_output_tokens: int,
        cost_multiplier: float = 1.0,
    ) -> float:
        """Conservative upper-bound estimate for a single LLM call."""
        raw = (
            (max(0, est_input_tokens) / 1_000_000.0) * input_per_mtok
            + (max(0, max_output_tokens) / 1_000_000.0) * output_per_mtok
        )
        return round(raw * max(0.01, float(cost_multiplier)), 8)

    def record_spend(
        self,
        agent: AgentState,
        provider_name: str,
        *,
        cost_usd: float,
        input_tokens: int,
        output_tokens: int,
        reasoning_tokens: int,
    ) -> bool:
        """Deduct actual call cost from agent wallet and track global/provider totals.

        Returns True if this call pushed the agent into `broke_muted` state.
        """
        with self._lock:
            charge = max(0.0, float(cost_usd))
            pkey = (provider_name or "mock").lower()

            self.total_spent_usd = round(self.total_spent_usd + charge, 8)
            self.provider_spent_usd[pkey] = round(self.provider_spent_usd.get(pkey, 0.0) + charge, 8)

            agent.wallet_usd = round(max(0.0, agent.wallet_usd - charge), 8)
            agent.total_spent_usd = round(agent.total_spent_usd + charge, 8)
            agent.total_input_tokens += max(0, int(input_tokens))
            agent.total_output_tokens += max(0, int(output_tokens))
            agent.total_reasoning_tokens += max(0, int(reasoning_tokens))

            newly_muted = False
            if agent.wallet_usd < self.guards.min_call_reserve_usd and agent.status != "eliminated":
                if agent.status != "broke_muted":
                    newly_muted = True
                agent.status = "broke_muted"
            return newly_muted

    def transfer(self, sender: AgentState, recipient: AgentState, amount_usd: float) -> TransferResult:
        """Atomically move budget between two agents."""
        with self._lock:
            amt = round(float(amount_usd), 6)
            if amt <= 0:
                return TransferResult(False, "Transfer amount must be positive")
            if sender.spec.agent_id == recipient.spec.agent_id:
                return TransferResult(False, "Cannot transfer budget to self")
            if sender.status == "eliminated" or recipient.status == "eliminated":
                return TransferResult(False, "Eliminated agents cannot send or receive budget")
            # Keep sender above reserve unless they explicitly give up to their full balance
            if amt > sender.wallet_usd:
                return TransferResult(False, f"Insufficient balance (${sender.wallet_usd:.4f} < ${amt:.4f})")

            sender.wallet_usd = round(sender.wallet_usd - amt, 8)
            recipient.wallet_usd = round(recipient.wallet_usd + amt, 8)
            sender.transfers_sent_usd = round(sender.transfers_sent_usd + amt, 6)
            recipient.transfers_received_usd = round(recipient.transfers_received_usd + amt, 6)

            unmuted = False
            if recipient.status == "broke_muted" and recipient.wallet_usd >= self.guards.min_call_reserve_usd:
                recipient.status = "active"
                unmuted = True
            if sender.wallet_usd < self.guards.min_call_reserve_usd:
                sender.status = "broke_muted"

            return TransferResult(
                ok=True,
                reason="ok",
                amount_usd=amt,
                sender_balance=sender.wallet_usd,
                recipient_balance=recipient.wallet_usd,
                recipient_unmuted=unmuted,
            )

    def grant_or_fine(self, agent: AgentState, delta_usd: float) -> Tuple[float, bool]:
        """Big Boss live intervention: grant (>0) or fine (<0) an agent's wallet."""
        with self._lock:
            delta = round(float(delta_usd), 6)
            before_status = agent.status
            agent.wallet_usd = round(max(0.0, agent.wallet_usd + delta), 8)
            if delta > 0:
                agent.starting_wallet_usd = round(max(agent.starting_wallet_usd, agent.wallet_usd), 8)
            state_changed = False
            if agent.status != "eliminated":
                if agent.wallet_usd >= self.guards.min_call_reserve_usd and before_status == "broke_muted":
                    agent.status = "active"
                    state_changed = True
                elif agent.wallet_usd < self.guards.min_call_reserve_usd and before_status != "broke_muted":
                    agent.status = "broke_muted"
                    state_changed = True
            return agent.wallet_usd, state_changed

    def snapshot(self) -> Dict[str, object]:
        with self._lock:
            return {
                "total_spent_usd": round(self.total_spent_usd, 6),
                "run_max_usd": round(self.guards.run_max_usd, 4),
                "remaining_run_usd": round(max(0.0, self.guards.run_max_usd - self.total_spent_usd), 6),
                "provider_spent_usd": {k: round(v, 6) for k, v in self.provider_spent_usd.items()},
                "provider_max_usd": dict(self.guards.provider_max_usd),
            }
