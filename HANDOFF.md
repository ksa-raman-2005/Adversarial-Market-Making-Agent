# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`):
  - `types.py`: integer-tick/lot `Order`, `Fill`, `OrderResult`, `BookSnapshot`, `Side`, `OrderType`, `OrderStatus`, `STPPolicy`
  - `rng.py`: deterministic `derive_seed` (SHA-256) and `make_rng` (PCG64)
  - `book.py`: pure price-time FIFO `OrderBook` with trader index and `validate_invariants()`
  - `matching.py`: deterministic `MatchingEngine` with `LIMIT`/`MARKET`/`IOC`/`POST_ONLY`, closed-ID tracking, and explicit `STPPolicy` (default `CANCEL_NEWEST`, plus `CANCEL_RESTING` and `CANCEL_BOTH`)
  - `ledger.py`: `AccountLedger` (FIFO lot PnL, `FEE_SCALE = 10_000` exact bps fees) and `LedgerManager.verify_conservation()`
  - Tests: `tests/test_core_book.py`, `tests/test_core_ledger.py`, `tests/test_core_properties.py` (12 passed in 3.91s; ruff clean)

## In progress (file + function)
- none

## Next steps (ordered)
1. M2 Simulator (`src/mm/sim`): noise, informed, momentum, spoofing/layering flow, latency, volatility regime shifts; disjoint train/val/test seed ranges
2. M3 Strategy + M3b Risk gate (`src/mm/strategy`, `src/mm/risk`)
3. M4 Adapter (`src/mm/adapter`: `ExchangeAdapter`, `LocalSimAdapter`, documented `TournamentAdapter` stub)
4. M6 Evaluation harness (`src/mm/evaluate.py`, < 60s eval, < 3 min total `make run`)
5. M5 Multi-user FastAPI service (`src/mm/service` + 50-session load test)
6. M7 Hardening + M8 Docs

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)

## Run/test commands
- `make run` | `make test` | `make lint`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`); official problem ID/title; `SUBMISSION.md` template
