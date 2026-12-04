# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`): integer-tick/lot `OrderBook`, `MatchingEngine` (explicit `STPPolicy`, default `CANCEL_NEWEST`), exact `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 RNG; unit + Hypothesis property tests
- M2 Simulator (`src/mm/sim`): disjoint seed ranges (`TRAIN`, `VAL`, `TEST`, `STRESS`), regimes, background LP, noise/informed/momentum/spoof flows, latency queue + `pending_exposure()`, halt/resume
- M3 Strategy (`src/mm/strategy`) + M3b Risk gate (`src/mm/risk`): `ToxicityEstimator`, `AdversarialMM` (bounded inventory skew + Huber-clipped sigma^2), `NaiveBaselineMM`, `RiskGate`
- M4 Adapter (`src/mm/adapter`): `ExchangeAdapter`, `LocalSimAdapter`, documented `TournamentAdapter` stub
- M6 Evaluation harness (`src/mm/evaluate.py`):
  - Dynamically generates 4 `TEST` + 4 `STRESS` scenarios (800 steps each) at runtime (~2.3s)
  - Compares `NaiveBaselineMM` vs `AdversarialMM` on PnL, Sharpe, MaxInv, MaxDD, Markout, AS Loss, FillRate, and invariant checks
  - Measured results: TEST mean PnL `782.7` vs `631.9` (Sharpe `2.66` vs `0.93`, AS loss `894.7` vs `2155.2`); STRESS mean PnL `-300.9` vs `-1911.2` (+1610.4 improvement, AS loss `1714.9` vs `3789.9`); ALL mean PnL `+240.9` vs `-639.6` (+880.5 improvement)
  - Tests: `tests/test_evaluate.py` (28 total passed in 6.00s; ruff clean)

## In progress (file + function)
- none

## Next steps (ordered)
1. M5 Multi-user FastAPI service (`src/mm/service` + 50-session concurrent load test)
2. M7 Hardening (edge cases, fuzzing, deterministic replay, lint/type check)
3. M8 Docs (`README.md`, `SUBMISSION.md`) + final `make run` / `make test` verification

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)
- Disjoint seed ranges: TRAIN `[1M, 2M)`, VAL `[2M, 3M)`, TEST `[3M, 4M)`, STRESS `[4M, 5M)`
- Bounded inventory skew (`<= 0.70 * base_half`) and Huber-clipped `dm` prevent volatility-spike quote inversion

## Run/test commands
- `make run` | `make test` | `make lint`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`); official problem ID/title; `SUBMISSION.md` template
