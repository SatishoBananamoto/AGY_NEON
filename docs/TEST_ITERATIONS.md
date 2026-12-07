# Test & Tightening Iteration Log

Honest record of every multi-round test pass, defect found, root cause, and tightening applied before tomorrow's live show.

---

## Iteration 1 — Initial Full Suite & 12-Candidate End-to-End Dry Run

- **Ran:** `python3 -m neon_house doctor`, 10 unit/constraint tests, and full `shows/one_day_live.json --mock`.
- **Result:** All 10 unit tests passed, 4/4 Acts passed, **but inspecting the actual logs uncovered 7 real weaknesses:**
  1. **Single-turn wallet overshoot:** An agent with `$0.08` remaining could still fire a `deep` tier call and overshoot its wallet (`$0.175` spent) because pre-call checks only verified `wallet >= min_reserve`.
  2. **Over-aggressive mock cost multiplier (`6.0`):** Wiped out all 12 screening wallets by Tick 3 instead of separating disciplined models from chatterboxes.
  3. **Noisy anti-stall detector (21 interventions):** Sharing structured `CLUE:KEY=VAL` tokens inflated Jaccard similarity above `0.58`, causing false-positive repetition alerts.
  4. **Blind Screening wasn't wired to live UI Pause/Step/Stop:** Screening pods spawned local `HouseRunner` instances without binding `orchestrator.active_runner`.
  5. **Repetitive X thread highlights:** Posts 5, 6, and 7 were three duplicate `[BANKRUPTCY]` items while peer budget rescues and Confession Room entries were left out.
  6. **Mock per-act turn counter bug & clue punctuation noise:** Global turn counters prevented Stage 2 confessions/whispers from firing, and clue extraction kept trailing dots (`NORTH-7...`).
  7. **Missing visual cards & report:** Needed Screening Bracket SVG, Memory Diff Spotlight SVG, and full Markdown experiment report.

---

## Iteration 2 — Tightening & Regression Suite

- **Fixes applied:**
  - Added conservative pre-call `estimate_call_ceiling_usd` + automatic downgrade to `eco` (`BUDGET_FORCED_DOWNGRADE`) before calling the LLM.
  - Stripped `CLUE:...` tokens from echo similarity checks and raised the stall threshold to `0.68` (only when no submission exists).
  - Bound `on_pod_runner` callback into `ShowOrchestrator.active_runner` so Pause / Step / Emergency Stop work live during Stage 1 Blind Screening.
  - Enforced strict highlight tag diversity in X thread generation (`<= 1` highlight per tag category), added `04_screening_bracket.svg`, `05_memory_spotlight.svg`, and `experiment_report.md`.
  - Added Blind Screening leakage verification directly inside `neon_house doctor`.
  - Calibrated screening wallets & mock multipliers; fixed per-act turn indexing and clue punctuation trimming.
  - Added 4 new tests (forced eco downgrade, mid-run global cap halt, X diversity + 5 cards, live HTTP Big Boss controls + provider filtering).
- **Result:** 14/14 tests passed. Full `one_day_live` dry run spent `$6.68 / $80.00`, passed 4/4 acts, **cleanly separated top 6 disciplined finalists (2 Claude, 2 ChatGPT, 2 Gemini with `$0.0186–$0.0192` left) from the 3 chatterboxes who burned out to `$0.0000` at Tick 2**, recorded 5 confessions, 3 peer unmute rescues, and produced a 9-post diverse X thread (max 246/280 chars) + 5 SVG cards.

---

## Iteration 3 — Live-Show Resilience & Wire-Format Audit

- **Additional issues caught in audit:**
  1. **Offline `export-x` dropped Blind Screening summary:** Re-running `python3 -m neon_house export-x --run ...` from disk didn't reconstruct `screening_summary` from `SCREENING_COMPLETE` in SQLite.
  2. **Transient live API rate limits (HTTP 429/5xx):** Live show turns failed immediately without bounded retry backoff.
  3. **Live provider wire payloads & SVG XML validity needed explicit automated verification.**
- **Fixes applied:**
  - `export_x_package` now automatically reconstructs `screening_summary` from recorded `SCREENING_COMPLETE` events when not passed explicitly.
  - Added bounded exponential retry (`1.5s`, `3.5s`) on retryable provider errors (`PROVIDER_RETRY` event logged) in `HouseRunner`.
  - Increased `/api/events` page limit to `1000` for instant catch-up on mobile browser refresh.
  - Added `tests/test_providers_and_exports.py`: mocked-HTTP wire tests for Anthropic (effort + 400 fallback), OpenAI Responses API (`reasoning.effort` + `reasoning_tokens`), Gemini (`thinkingLevel` + legacy `thinkingBudget` + separate `thoughtsTokenCount` billing), Factory CLI (`droid exec -o json` success + `usage_limit`), SVG XML tree validation on all 5 cards, and offline `export-x` verification.
- **Factory CLI live probe note:** Verified `droid exec -o json` live on `kv-devin-1`; Factory CLI currently returns `error_code: "usage_limit"` (`402 linked_organization_spend_limit_reached`, matching the 5 Dec 2026 free credit end date). Adapter schema parsing is verified against the real Factory CLI response format, while live paid API calls (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`) remain `NOT VERIFIED` until keys are exported tomorrow morning.
