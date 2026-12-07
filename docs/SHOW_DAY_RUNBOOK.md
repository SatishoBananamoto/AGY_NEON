# NEON HOUSE — Live Show-Day Runbook

Follow this checklist tomorrow before launching the live one-day experiment.

---

## 1. Pre-Flight Setup (2 Minutes)

### Step A — Export your API keys (in the shell only — never commit them)
```bash
cd /home/kv/SatishoBananamoto/AGY_NEON

# Set only the providers you want to use tomorrow:
export ANTHROPIC_API_KEY="sk-ant-..."
export OPENAI_API_KEY="sk-..."
# Optional:
export GEMINI_API_KEY="AIza..."
```

### Step B — Verify connectivity & check model catalog (costs ~$0.01)
```bash
python3 -m neon_house doctor
```
This checks which provider keys are loaded, validates `config/models.json`, verifies `shows/one_day_live.json`, and confirms zero leftover locks.

### Step C — Review your hard budget ceilings
Open `shows/one_day_live.json` (or override on the CLI) and verify:
- `budget_guards.run_max_usd` (recommended first live test: `$15.00`; full one-day show: `$80.00–$150.00`)
- `budget_guards.provider_max_usd`:
  - `anthropic`: `$90.00` (leaves `$10` safety margin on your `$100` balance)
  - `openai`: `$90.00` (leaves `$10` safety margin on your `$100` balance)
  - `google`: `$30.00` (or `$0` if not using Google yet)

---

## 2. Launching the Live Big Boss Control Room

```bash
python3 -m neon_house serve --host 127.0.0.1 --port 8765
```

- **On this machine / SSH tunnel (Termius port forwarding):** Forward local port `8765` to `127.0.0.1:8765` and open `http://127.0.0.1:8765` on your phone or laptop.
- Never expose port `8765` publicly without authentication.

---

## 3. Running the Live One-Day Experiment

### Recommended Flow (From the Control Room UI or CLI)

1. **Quick Sanity Warm-Up (~$1–$2, 5 minutes):**
   - Load `shows/quick_pilot.json` with `run_max_usd = 2.00` to confirm all live providers respond cleanly and usage metering matches expectations.
2. **Stage 1 — Blind Screening (~$3–$8, 15–25 minutes):**
   - Launch `shows/one_day_live.json` starting at Stage 1 (Blind Screening).
   - Watch candidates operate under strict 180-char speech / 350-char memory / tiny wallet limits with zero hint of the real House.
   - Review the **Screening Leaderboard** in the Control Room. Toggle any manual wildcard picks if desired, then click **Advance Finalists to Real House**.
3. **Stage 2 — The Real House (4 Acts, Live Big Boss Controls):**
   - Watch **Act 1 (The Split Ledger)** — observe the finalists waking up with only their screening notebooks and larger limits.
   - Use **Step 1 Tick**, **Pause / Resume**, **Drop Twist**, **Grant / Fine Budget**, **Summon to Confession Room**, or **Broadcast Announcement** whenever you want to run a live perturbation.
   - Use **EMERGENCY STOP** at any time to halt immediately without losing a single event.

---

## 4. Exporting for X (During & After the Show)

Every run writes live to `runs/<run_id>/`. You can trigger a fresh X export anytime from the **X Studio** tab in the Control Room, or via CLI:

```bash
python3 -m neon_house export-x --run runs/<run_id>
```

Outputs in `runs/<run_id>/x_exports/`:
- `thread.md` — Copy-ready numbered X thread (every post verified `<= 280` chars) with real experimental stats.
- `highlights.json` — Top scored moments (bankruptcies, memory deletions, clue breakthroughs, confessionals).
- `cards/` — High-contrast SVG visual cards (scoreboard, wallet race, memory diff spotlight, quote cards). Convert any SVG to PNG if desired, or screenshot directly from the X Studio tab.

**Reminder:** Nothing is ever posted to X automatically. You review and publish everything yourself.
