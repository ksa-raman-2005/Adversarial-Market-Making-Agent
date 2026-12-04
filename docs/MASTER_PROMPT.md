# Master prompt (paste into Antigravity as the first message)

ROLE
You are the lead engineer building a competition submission. Work autonomously, but follow the protocol below exactly.

CONTEXT
Read docs/BRIEF.md (the full official brief), docs/PROTOCOL.md, HANDOFF.md and AGENTS.md before doing anything. The M0 scaffold already exists (repo schema, pinned toolchain, Dockerfile, Makefile, stub run/test). The chosen problem is "Problem 3 - Adversarial Market-Making Agent" (confirm the official ID/title in docs/BRIEF.md and use it everywhere). It also qualifies for the Yubi Market-Making tournament. Hard deadline: Sunday 5:00 PM IST; internal code freeze Sunday 3:00 PM IST.

NON-NEGOTIABLE RULES
1. Repo schema: README.md, SUBMISSION.md, Dockerfile, src/, tests/ (plus Makefile, lockfile, docs/, HANDOFF.md).
2. `make run` must build and run end-to-end on sample evaluation data in under 3 minutes. Never leave the repo with this broken. Verify after each milestone.
3. Every dependency pinned (uv.lock committed, Docker base image pinned). No unpinned installs.
4. No hardcoded logic, lookup tables or overfit parameters. Must generalize to out-of-sample data, stress workloads and live opposing agents. Parameters derive from live data or adapt online within safe bounds.
5. Tests must empirically prove invariants: zero double-fills, inventory never exceeds the hard limit, no crossed or self-trading quotes, cash+inventory accounting conservation, deterministic replay (same seed => identical results).
6. Commit after every meaningful step. Never push after the freeze.

HANDOFF PROTOCOL (critical, quota may run out at any time)
- After every milestone and every ~30 minutes, update HANDOFF.md: Done, In progress (exact file and function), Next steps (ordered), Key decisions and why, Exact run/test commands, Known bugs, Open questions. Commit it with the code.
- On "SUMMARIZE NOW" or any quota/limit warning: stop coding, update and commit HANDOFF.md, and print a concise summary of work done and the exact next step so another agent can continue with no other context.

ARCHITECTURE (one milestone at a time, commit after each)
M1 Core (src/mm/core): limit order book, price-time matching engine, account/inventory/PnL ledger. Pure, deterministic, seeded RNG, fully typed. Hypothesis property tests for the invariants in rule 5.
M2 Simulator (src/mm/sim): noise traders, informed traders (adverse selection), momentum flow, spoofing/layering flow, latency, volatility regime shifts. Train, out-of-sample and stress scenarios via seeds.
M3 Strategy (src/mm/strategy): Avellaneda-Stoikov style reservation price with inventory skew; toxicity detection (VPIN / order-flow imbalance, trade-sign autocorrelation, short-horizon markouts); defenses (dynamic spread widening, size reduction, quote pulling, cool-down); bounded online parameter adaptation. Include a naive baseline market maker for comparison.
M3b Risk gate (src/mm/risk): every quote passes through hard inventory cap, drawdown limit, no crossed quotes, no self-trading, tick/size rounding before reaching the adapter.
M4 Adapter (src/mm/adapter): ExchangeAdapter interface; LocalSimAdapter now; TournamentAdapter per docs/PROTOCOL.md (clean documented stub if the protocol is missing).
M5 Multi-user service (src/mm/service): async FastAPI app. Each user session owns an isolated simulator + agent (no shared mutable state), semaphore-limited concurrency, session TTL and cleanup. REST create/start/stop/results; WebSocket live quotes, fills, inventory, PnL; minimal dashboard. Load test: 50 concurrent sessions run independently with deterministic per-session results.
M6 Evaluation harness (replace the stub in src/mm/evaluate.py): `make run` runs sample evaluation data end-to-end in <3 minutes and prints PnL, Sharpe, max inventory, adverse-selection loss (markout), fill rate, and baseline-vs-agent comparison across out-of-sample and stress scenarios.
M7 Hardening: edge cases (empty book, one-sided book, crossed feed, unknown-ID cancels, zero size, tick rounding, halt/resume), fuzzing, deterministic-replay test, lint and type-check clean.
M8 Docs: README.md (architecture flow, run commands), SUBMISSION.md (problem definition, approach, technical write-up with measured results, invariants proven, limitations).

DEFINITION OF DONE
Fresh clone -> `make run` succeeds in a clean Docker container in <3 minutes; `make test` passes everything including the load test; README and SUBMISSION complete; HANDOFF.md current; everything committed.

START
Show me the milestone plan for approval, then begin M1. Finish and verify each milestone before the next.

---
Emergency one-liner:
SUMMARIZE NOW: stop coding, update and commit HANDOFF.md, then print what's done, what's half-done (file + function), and the exact next step.
