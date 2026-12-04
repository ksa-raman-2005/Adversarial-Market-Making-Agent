# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`): integer-tick/lot `OrderBook`, `MatchingEngine` (explicit `STPPolicy`, default `CANCEL_NEWEST`), exact `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 RNG; unit + Hypothesis property tests
- M2 Simulator (`src/mm/sim`): disjoint seed ranges (`TRAIN`, `VAL`, `TEST`, `STRESS`), regimes, background LP, noise/informed/momentum/spoof flows, latency queue + `pending_exposure()`, halt/resume
- M3 Strategy (`src/mm/strategy`) + M3b Risk gate (`src/mm/risk`): `ToxicityEstimator`, `AdversarialMM`, `NaiveBaselineMM`, `RiskGate` (exact tick/lot rounding, inventory cap with in-flight exposure, drawdown kill-switch, no-cross/STP)
- M4 Adapter (`src/mm/adapter`):
  - `interface.py`: `ExchangeAdapter` ABC, `AdapterStepUpdate`, `run_episode()` enforcing `ApprovedQuotes` boundary
  - `local_sim.py`: `LocalSimAdapter` wrapping `MarketSimulator`
  - `tournament.py`: documented `TournamentAdapter` stub raising `NotImplementedError` pending `docs/PROTOCOL.md`
  - Tests: `tests/test_adapter.py` (25 total passed in 0.72s; ruff clean)

## In progress (file + function)
- none

## Next steps (ordered)
1. M6 Evaluation harness (`src/mm/evaluate.py`, < 60s eval, < 3 min total `make run`)
2. M5 Multi-user FastAPI service (`src/mm/service` + 50-session load test)
3. M7 Hardening + M8 Docs

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)
- Disjoint seed ranges: TRAIN `[1M, 2M)`, VAL `[2M, 3M)`, TEST `[3M, 4M)`, STRESS `[4M, 5M)`
- `ExchangeAdapter.apply_quotes` accepts strictly `ApprovedQuotes` from `RiskGate`; `TournamentAdapter` remains a documented stub until protocol arrives

## Run/test commands
- `make run` | `make test` | `make lint`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`); official problem ID/title; `SUBMISSION.md` template
