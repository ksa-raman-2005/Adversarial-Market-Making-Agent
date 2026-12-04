# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`): integer-tick/lot `OrderBook`, `MatchingEngine` (explicit `STPPolicy`, default `CANCEL_NEWEST`), exact `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 RNG; unit + Hypothesis property tests
- M2 Simulator (`src/mm/sim`): disjoint seed ranges (`TRAIN`, `VAL`, `TEST`, `STRESS`), regimes, background LP, noise/informed/momentum/spoof flows, latency queue + `pending_exposure()`, halt/resume
- M3 Strategy (`src/mm/strategy`) + M3b Risk gate (`src/mm/risk`): `ToxicityEstimator`, `AdversarialMM`, `NaiveBaselineMM`, `RiskGate`
- M4 Adapter (`src/mm/adapter`): `ExchangeAdapter`, `LocalSimAdapter`, documented `TournamentAdapter` stub
- M6 Evaluation harness (`src/mm/evaluate.py`): dynamic runtime `TEST` + `STRESS` benchmark (`2.30s`), baseline vs agent comparison, supports `--seed-offset` / `MM_EVAL_SEED_OFFSET`
- M5 Multi-user service (`src/mm/service`): isolated FastAPI + WebSocket service, semaphore concurrency, TTL cleanup, 50-session load test + two-session kill-switch isolation test
- M7 Hardening (`tests/test_hardening.py`): edge cases, Hypothesis fuzzing, halt/resume recovery, exact-equality deterministic replay, strict `ruff` (`E,F,I,B,UP,SIM`) clean
- M8 Docs: `README.md` complete; `SUBMISSION.md` rewritten to organizer 8-section <=800-word spec (`743` words) with candidate details (`C.K.S.A. Hemanth Raman`, `VIT-AP University | 23BCE9707`) and real measured results
- Docker verification: `make run` `5.464s`; fresh-clone `make run` `37.563s` (cold Docker build `34.3s`, eval `2.30s`)

## In progress (file + function)
- none

## Next steps (ordered)
1. Push `main` to `origin` before Sunday 3:00 PM IST internal freeze
2. Record the pushed `git rev-parse HEAD` commit SHA in the submission portal (and optionally update `Target Commit Hash` if submitting pre-freeze)

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)
- Disjoint seed ranges: TRAIN `[1M, 2M)`, VAL `[2M, 3M)`, TEST `[3M, 4M)`, STRESS `[4M, 5M)`

## Run/test commands
- `make run` | `make test` | `make lint`
- Seed-offset eval: `uv run --frozen python -m mm.evaluate --seed-offset 100`
- Service: `uv run --frozen uvicorn mm.service.app:app --host 0.0.0.0 --port 8000`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`) if provided by coordinator later
