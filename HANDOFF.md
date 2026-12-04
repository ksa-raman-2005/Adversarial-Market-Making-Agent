# Handoff
(Updated after every milestone and every ~30 minutes. Commit it with the code.)

## Done
- M0 scaffold: repo schema, pinned toolchain, Dockerfile, Makefile, stub `make run` / `make test`
- M1 Core (`src/mm/core`): integer-tick/lot `OrderBook`, `MatchingEngine` (explicit `STPPolicy`, default `CANCEL_NEWEST`), exact `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 RNG; unit + Hypothesis property tests
- M2 Simulator (`src/mm/sim`): disjoint seed ranges (`TRAIN`, `VAL`, `TEST`, `STRESS`), regimes, background LP, noise/informed/momentum/spoof flows, latency queue + `pending_exposure()`, halt/resume
- M3 Strategy (`src/mm/strategy`) + M3b Risk gate (`src/mm/risk`): `ToxicityEstimator`, `AdversarialMM`, `NaiveBaselineMM`, `RiskGate`
- M4 Adapter (`src/mm/adapter`): `ExchangeAdapter`, `LocalSimAdapter`, documented `TournamentAdapter` stub
- M6 Evaluation harness (`src/mm/evaluate.py`): dynamic runtime `TEST` + `STRESS` benchmark (~2.2s in Docker), baseline vs agent comparison
- M5 Multi-user service (`src/mm/service`):
  - `models.py`: Pydantic request/response schemas
  - `manager.py`: `SessionManager` with isolated per-session simulator+agent+risk-gate (zero shared mutable state), `asyncio.Semaphore` concurrency bound, TTL expiration sweeper
  - `app.py`: async FastAPI REST (`/sessions`, `/start`, `/stop`, `/results`, `/health`), WebSocket `/ws/sessions/{id}`, minimal dashboard `/`
  - Tests: `tests/test_service.py` including WebSocket live stream, TTL cleanup, and **50-concurrent-session load test** verifying deterministic per-session isolation (31 total passed in 8.34s; ruff clean)

## In progress (file + function)
- none

## Next steps (ordered)
1. M7 Hardening (edge cases: empty/one-sided/crossed feed, unknown cancels, zero size, tick rounding, halt/resume; fuzzing; deterministic replay; lint & type-check clean)
2. M8 Docs (`README.md`, `SUBMISSION.md`) + final clean Docker `make run` and `make test`

## Key decisions
- Problem 3 (Adversarial Market-Making Agent); Python 3.12; uv lockfile (uv 0.11.32); numpy only (no torch/pandas)
- Strictly integer ticks and integer lots across core order book and matching engine
- Exact integer cash+fee conservation via `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units)
- Explicit default STP policy: `STPPolicy.CANCEL_NEWEST` (documented in `src/mm/core` and `docs/PROTOCOL.md`)
- Disjoint seed ranges: TRAIN `[1M, 2M)`, VAL `[2M, 3M)`, TEST `[3M, 4M)`, STRESS `[4M, 5M)`

## Run/test commands
- `make run` | `make test` | `make lint`
- Service: `uv run --frozen uvicorn mm.service.app:app --host 0.0.0.0 --port 8000`

## Known bugs
- none

## Open questions
- Tournament protocol (`docs/PROTOCOL.md`); official problem ID/title; `SUBMISSION.md` template
