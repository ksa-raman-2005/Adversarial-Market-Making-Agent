# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`): integer-tick/lot `OrderBook`, `MatchingEngine` (explicit `STPPolicy`, default `CANCEL_NEWEST`), exact `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 RNG; unit + Hypothesis property tests
- M2 Simulator (`src/mm/sim`): disjoint seed ranges (`TRAIN`, `VAL`, `TEST`, `STRESS`), regimes, background LP, noise/informed/momentum/spoof flows, latency queue + `pending_exposure()`, halt/resume
- M3 Strategy (`src/mm/strategy`) + M3b Risk gate (`src/mm/risk`): `ToxicityEstimator`, `AdversarialMM`, `NaiveBaselineMM`, `RiskGate`
- M4 Adapter (`src/mm/adapter`): `ExchangeAdapter`, `LocalSimAdapter`, documented `TournamentAdapter` stub
- M6 Evaluation harness (`src/mm/evaluate.py`): dynamic runtime `TEST` + `STRESS` benchmark (~2.2s), baseline vs agent comparison, supports `--seed-offset` / `MM_EVAL_SEED_OFFSET` and `--steps` / `MM_EVAL_STEPS`
- M5 Multi-user service (`src/mm/service`): isolated FastAPI + WebSocket service, semaphore concurrency, TTL cleanup, 50-session load test + two-session kill-switch isolation test
- M7 Hardening (`tests/test_hardening.py`): edge cases, Hypothesis fuzzing, halt/resume recovery, exact-equality deterministic replay
- Anti-overfit audit (Step 3): confirmed disjoint seed ranges, runtime scenario generation (`data/sample` empty), zero lookup tables, and generalization verified on second unseen offset (`--seed-offset 100`: Adv-MM Mean PnL `+289.7` vs Baseline `-452.8`, AS Loss `1053.6` vs `4004.4`)

## In progress (file + function)
- none

## Next steps (ordered)
1. M8 Docs (`README.md`, `SUBMISSION.md`)
2. Final verification (`make test`, `make lint`, user Docker `make run` + fresh-clone check)
3. Optional `E501` line-length cleanup if quota remains

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)
- Disjoint seed ranges: TRAIN `[1M, 2M)`, VAL `[2M, 3M)`, TEST `[3M, 4M)`, STRESS `[4M, 5M)`
- `evaluate.py` exposes `--seed-offset` / `MM_EVAL_SEED_OFFSET` for out-of-sample generalization checks across fresh seed windows

## Run/test commands
- `make run` | `make test` | `make lint`
- Seed-offset eval: `uv run --frozen python -m mm.evaluate --seed-offset 100`
- Service: `uv run --frozen uvicorn mm.service.app:app --host 0.0.0.0 --port 8000`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`); official problem ID/title; `SUBMISSION.md` template
