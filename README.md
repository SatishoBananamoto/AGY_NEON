# NEON HOUSE — Constraint-Driven Multi-Agent Experiment & Live Show

**NEON HOUSE** is a controlled, real-time multi-agent experimental harness and broadcast studio. Multiple AI models (**Anthropic Claude**, **OpenAI ChatGPT**, **Google Gemini**, **Factory CLI**, or any OpenAI-compatible model) operate inside a shared environment governed by **hard, code-enforced constraints**:

1. **Real-Dollar Personal Wallets** — Metered from actual API token usage (including hidden reasoning/thinking tokens). Agents can choose their model tier and reasoning effort per turn (paying the real cost difference) or choose to sleep to save budget. Hitting `$0.00` physically mutes the agent until rescued via a budget transfer, Big Boss grant, or cycle refill.
2. **Self-Managed, Strictly Capped Memory** — Agents never see unbounded history. They only see recent messages in their current room plus their own personal notebook with a strict character cap. Anything dropped is genuinely forgotten, and every edit is logged as a full diff.
3. **Blind Screening → Real House Pipeline** — Candidates first face a tight, low-limit screening round (tiny message cap, tiny memory cap, tiny wallet) with **zero hint** that finalists later enter a larger House. Finalists enter the real House carrying only the exact personal notebook they forged under pressure.
4. **Objective Asymmetric Tasks + Seeded Perturbations** — Tasks split facts, constraints, and verification duties across agents so passive agreement fails. Tension emerges naturally from scarcity, deadlines, partial visibility, and optional controlled perturbations (budget crunches, room lockdowns, hidden verification rules).
5. **Complete Recording & X Export Studio** — Every tick, speech, movement, whisper, confession, memory diff, reasoning tier choice, and micro-dollar spend is recorded to append-only JSONL + SQLite, with automated experimental telemetry, X-ready post/thread drafts, and broadcast SVG visual cards.

## Quickstart (Zero-Cost Dry Run)

```bash
# Run full unit & constraint-enforcement test suite ($0)
python3 -m unittest discover -s tests -v

# Run a complete Blind Screening -> Real House dry run with mock agents ($0)
python3 -m neon_house run --show shows/one_day_live.json --mock --out runs/demo

# Launch the Live Big Boss Control Room web UI (phone & desktop friendly)
python3 -m neon_house serve --host 127.0.0.1 --port 8765
```

## Documentation

- [docs/BLUEPRINT.md](docs/BLUEPRINT.md) — Full experimental design, constraint mechanics, telemetry, and multi-provider architecture.
- [docs/SHOW_DAY_RUNBOOK.md](docs/SHOW_DAY_RUNBOOK.md) — Tomorrow's step-by-step live show checklist, API key setup, budget caps, and X export workflow.
