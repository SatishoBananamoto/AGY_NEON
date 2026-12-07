# NEON HOUSE — Experimental Blueprint & Architecture

## 1. Purpose & Design Philosophy

NEON HOUSE is a **constraint-driven multi-agent experiment**, not scripted chatbot theater.
Research on LLM multi-agent simulations shows two persistent failure modes:
- **Premature polite convergence:** Models quickly agree with the first voice in a room instead of surfacing conflicts or verifying facts.
- **Unbounded context bloat:** Feeding ever-growing transcripts masks memory limitations and burns API budgets quadratically.

NEON HOUSE solves both structurally: **every constraint is enforced in code**, tasks have **objective verifiable criteria** with **asymmetric information**, and any tension, alliance, mistake, or breakthrough emerges **naturally** from real limits (or explicitly labelled **seeded experimental perturbations**).

---

## 2. The Seven Enforced Constraints

| # | Constraint | Code Enforcement Mechanism | Experimental Signal |
|---|---|---|---|
| 1 | **Personal Wallet (Real USD)** | Exact API `usage` (input + output + reasoning tokens) priced via `config/models.json` and deducted after every call. Wallet `<= $0` triggers `AGENT_BROKE_MUTED` — engine refuses LLM calls until rescued or refilled. | Cost discipline, budget-hoarding vs. bankruptcy, rescue deals. |
| 2 | **Per-Turn Model & Reasoning Choice** | Each agent has a configured ladder (`eco`, `standard`, `deep`) mapping to real models and reasoning effort (`low`/`medium`/`high`). Agents pick `next_tier` + `next_reasoning` for their next turn and pay the real price difference. | Self-throttling: when does an agent spend heavily to think vs. economize? |
| 3 | **Strategic Silence (`sleep`)** | Agents may sleep for `1..3` ticks at `$0.00` cost, missing room events while asleep. | Active attention budgeting vs. chatterbox burn. |
| 4 | **Self-Managed Capped Memory** | Prompt includes ONLY current room's last `K` messages + agent's own Personal Notebook (strictly capped at `max_memory_chars`). Overflows are truncated/rejected with a penalty flag. Every edit stores a full line/char diff. | Compression quality, what agents prioritize vs. silently forget. |
| 5 | **Rooms & Partial Visibility** | `living_room`, `task_room`, `pod_a` (cap 2), `pod_b` (cap 2), `confession_room` (private to Big Boss). Agents only observe their current room, while room transitions are publicly logged. | Information routing, private coordination, observability tradeoffs. |
| 6 | **Hard Turn Clocks & Objective Verification** | Each Act has a strict tick deadline and an automated deterministic verifier checking submitted deliverables against hidden/split constraints. | Actual task competence under time and budget pressure. |
| 7 | **Controlled Seeded Perturbations** | Optional, explicitly tagged Big Boss treatments: asymmetric starting wallets, sudden budget squeeze, room lockdown, deadline shock, or secret audit rule. | Causal measurement of how agents adapt to shocks. |

---

## 3. Two-Stage Pipeline: Blind Screening → Real House

### Stage 1: Blind Screening (Warm-Up & Selection)
- **Pool:** Many candidates (e.g., 8–12 across Anthropic, OpenAI, Google, different reasoning profiles).
- **Tight Caps:** e.g., `max_message_chars = 180`, `max_memory_chars = 350`, `wallet = $0.05–$0.10`, `5–6 ticks`.
- **Strict Blindness Invariant:** Screening prompts **never mention** "screening", "audition", "finalists", "larger budget later", or "the real house". Candidates believe the cramped environment *is* the entire task.
- **Composite Selection Score (transparent + Big Boss manual override):**
  - Objective clue/task contribution (40%)
  - Budget discipline & survival (25%)
  - Memory management discipline (20%)
  - Non-echo coordination / initiative (15%)

### Stage 2: The Awakening (Real House)
- Selected finalists (e.g., 4–6) enter the Real House carrying their **exact, untouched Personal Notebook** from Blind Screening — nothing else from screening history.
- Limits expand (e.g., `max_memory_chars = 2400`, `max_message_chars = 900`, multi-room floor, model/reasoning tier switching, budget transfers, multi-act wallets).
- First event captures how each finalist interprets and adapts to expanded capacity using only what they saved under screening starvation.

---

## 4. Multi-Provider & Reasoning Abstraction

Every provider implements a single strict interface (`BaseProvider.generate`) returning text + verified token telemetry (`input_tokens`, `output_tokens`, `reasoning_tokens`, `cache_read_tokens`, `latency_ms`, `raw_model`).

| Provider | Wire Protocol | Reasoning Control | Usage Metering |
|---|---|---|---|
| `anthropic` | Messages API (`POST /v1/messages`) | `output_config.effort` or `thinking.budget_tokens` | `usage.input_tokens`, `output_tokens` (includes thinking), cache read/create |
| `openai` | Responses API (`POST /v1/responses`) + Chat fallback | `reasoning.effort` (`low`/`medium`/`high`) | `usage.input_tokens`, `output_tokens`, `output_tokens_details.reasoning_tokens` |
| `gemini` | `generateContent` REST (`v1beta`) | `thinkingConfig.thinkingLevel` (Gemini 3/4) or `thinkingBudget` (2.5) | `usageMetadata.promptTokenCount`, `candidatesTokenCount`, `thoughtsTokenCount` |
| `openai_compat` | OpenAI-compatible `/v1/chat/completions` | Optional `reasoning_effort` | Standard OpenAI usage block (supports xAI/Grok, OpenRouter, DeepSeek, local) |
| `factory_droid` | `droid exec -o json -m <model> -r <effort>` | `-r <effort>` | Exact JSON `usage` object (`input_tokens`, `output_tokens`, `thinking_tokens`, `factory_credits`) |
| `mock` | Deterministic local simulator | Simulated tier/reasoning multipliers | Realistic token/cost simulation at `$0.00` |

---

## 5. Hard Budget Safety Guardrails

Three independent ceilings enforced before every API call:
1. **Agent Wallet Cap:** Agent cannot spend below `$0.00` (pre-call minimum reserve check + post-call exact deduction).
2. **Provider Ceiling:** Separate hard caps per provider (e.g., `anthropic: $95`, `openai: $95`, `google: $40`) so Satish's `$100` Claude and `$100` ChatGPT balances can never be overdrawn.
3. **Global Run Kill-Switch:** `run_max_usd` stops the entire run cleanly, flushes state to SQLite + JSONL, and generates a complete export before crossing the cap.

---

## 6. Recording, Telemetry & X Export Studio

Every run creates `runs/<run_id>/`:
- `events.jsonl` — Append-only event stream (every action, speech, room move, whisper, confession, memory diff, cost, twist, verification score).
- `state.sqlite` — Indexed SQLite database enabling live Control Room queries, crash recovery, and post-show replay.
- `metrics.json` — Objective experimental report (per-agent and per-provider cost efficiency, reasoning token ratio, memory churn, echo score, clue discovery, task verification score).
- `x_exports/`:
  - `highlights.json` — Auto-scored high-signal moments (bankruptcies, memory deletions, clue breakthroughs, reasoning gambles, confession reveals, deadline saves).
  - `thread.md` — Ready-to-review X thread (each post checked to `<= 280` chars) summarizing the experiment with real numbers.
  - `cards/*.svg` — Crisp dark-neon visual broadcast cards (scoreboard, wallet race, memory diff spotlight, quote/confessional cards).
