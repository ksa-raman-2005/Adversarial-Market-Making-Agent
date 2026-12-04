# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`): integer-tick/lot `OrderBook`, `MatchingEngine` (explicit `STPPolicy`, default `CANCEL_NEWEST`), exact `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 RNG; unit + Hypothesis property tests (12 passed)
- M2 Simulator (`src/mm/sim`):
  - `scenarios.py`: disjoint seed ranges (`TRAIN`, `VAL`, `TEST`, `STRESS`), `Regime` (`LOW_VOL`, `NORMAL`, `HIGH_VOL`, `TOXIC_BURST`), dynamic runtime `generate_scenario`
  - `flows.py`: background LP, noise flow, informed adverse-selection flow, momentum flow, spoofing/layering flow
  - `market.py`: `MarketSimulator` with configurable `mm_latency_steps`, spoof expiration, halt/resume, continuous book & ledger invariant verification
  - Tests: `tests/test_sim.py` (16 total passed in 0.53s; ruff clean)

## In progress (file + function)
- none

## Next steps (ordered)
1. M3 Strategy + M3b Risk gate (`src/mm/strategy`, `src/mm/risk`)
2. M4 Adapter (`src/mm/adapter`: `ExchangeAdapter`, `LocalSimAdapter`, documented `TournamentAdapter` stub)
3. M6 Evaluation harness (`src/mm/evaluate.py`, < 60s eval, < 3 min total `make run`)
4. M5 Multi-user FastAPI service (`src/mm/service` + 50-session load test)
5. M7 Hardening + M8 Docs

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)
- Disjoint seed ranges: TRAIN `[1M, 2M)`, VAL `[2M, 3M)`, TEST `[3M, 4M)`, STRESS `[4M, 5M)`

## Run/test commands
- `make run` | `make test` | `make lint`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`); official problem ID/title; `SUBMISSION.md` template
