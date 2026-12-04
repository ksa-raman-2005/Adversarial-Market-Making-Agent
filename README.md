# Yubi Challenge — Problem 3: Adversarial Market-Making Agent

An autonomous, deterministic, adversarial market-making engine and multi-user simulation service engineered for **Problem 3: Adversarial Market-Making Agent** (and the **Yubi Market-Making Challenge** bonus track).

## Quick Start

### End-to-End Evaluation (Single Command, `< 3 min`)
```bash
make run          # builds pinned Docker image (python:3.12.8-slim-bookworm + uv==0.11.32) and runs mm.evaluate
```

### Local Development (Frozen `uv.lock`)
```bash
uv sync --frozen
uv run --frozen python -m mm.evaluate                      # default TEST + STRESS evaluation (seed_offset=0)
uv run --frozen python -m mm.evaluate --seed-offset 100     # alternative disjoint TEST + STRESS window
MM_EVAL_SEED_OFFSET=100 uv run --frozen python -m mm.evaluate
```

### Tests & Linting
```bash
make test         # unit, edge-case, Hypothesis property/fuzz, and 50-session load tests (~8s)
make lint         # ruff check src tests
```

### Multi-User Async Service & Live Dashboard
```bash
uv run --frozen uvicorn mm.service.app:app --host 0.0.0.0 --port 8000
```
- Dashboard: `http://localhost:8000/`
- REST: `GET /health`, `POST /sessions`, `GET /sessions`, `POST /sessions/{id}/start`, `POST /sessions/{id}/stop`, `GET /sessions/{id}/results`, `DELETE /sessions/{id}`
- WebSocket: `ws://localhost:8000/ws/sessions/{id}` (live quotes, fills, inventory, equity, toxicity)

---

## Architecture & Execution Flow

```
ExchangeAdapter (LocalSimAdapter or TournamentAdapter stub)
   │  AdapterStepUpdate (L2 BookSnapshot, public fills, own fills, position, cash, exposure, halted)
   ▼
BaseMarketMaker (AdversarialMM or NaiveBaselineMM)
   │  Causal ToxicityEstimator (VPIN, OFI, trade-sign autocorr, markouts) + Avellaneda-Stoikov pricing
   │  QuoteProposal (raw unvalidated bid/ask prices and sizes)
   ▼
RiskGate (mandatory pre-trade safety barrier)
   │  Hard inventory cap (position + resting + in-flight), drawdown kill-switch,
   │  tick/lot rounding, invalid/crossed feed rejection, post-only & STP clamps, bid < ask
   │  ApprovedQuotes (strictly integer ticks and integer lots)
   ▼
ExchangeAdapter.apply_quotes(ApprovedQuotes)
```

### Self-Trade Prevention (STP) Policy
Configured explicitly via `STPPolicy` in `src/mm/core/types.py` and `MatchingEngine`:
- **Default (`STPPolicy.CANCEL_NEWEST`)**: When an incoming aggressive order encounters a resting order from the same `trader_id`, matching halts immediately and the remaining incoming order is canceled, preserving the resting quote's FIFO queue priority with zero self-trade fills.
- Also implemented and tested: `STPPolicy.CANCEL_RESTING` and `STPPolicy.CANCEL_BOTH`.

### Disjoint Seed Splits (Anti-Overfitting)
`src/mm/sim/scenarios.py` enforces pairwise-disjoint seed ranges and generates all scenarios dynamically at runtime (no stored replay paths or lookup tables):
- `TRAIN`: `[1,000,000, 1,999,999]`
- `VAL`: `[2,000,000, 2,999,999]`
- `TEST`: `[3,000,000, 3,999,999]`
- `STRESS`: `[4,000,000, 4,999,999]`

### Repository Layout

| Path | Responsibility |
|---|---|
| `src/mm/core/` | Pure integer-tick/lot `OrderBook`, price-time `MatchingEngine` (STP), `AccountLedger` / `LedgerManager` (`FEE_SCALE = 10_000`), SHA-256/PCG64 `rng` |
| `src/mm/sim/` | Multi-agent market simulator: noise, informed (adverse selection), momentum, spoofing/layering, latency queue, Markov volatility regimes |
| `src/mm/strategy/` | `ToxicityEstimator`, `AdversarialMM` (AS pricing, spread/size/pull/cool-down defenses, bounded online adaptation), `NaiveBaselineMM` |
| `src/mm/risk/` | `RiskGate` enforcing hard caps, drawdown kill-switch, rounding, invalid/crossed feed rejection, and no-cross/STP invariants |
| `src/mm/adapter/` | `ExchangeAdapter` interface, `LocalSimAdapter`, documented `TournamentAdapter` stub |
| `src/mm/service/` | Async FastAPI + WebSocket multi-user server with isolated per-session state, semaphore concurrency limit, TTL sweeper, and dashboard |
| `src/mm/evaluate.py` | End-to-end runtime evaluation harness (`make run`) |
| `tests/` | Unit, edge-case, Hypothesis property/fuzz, replay, evaluation, and 50-session concurrency load tests |
| `docs/` | `BRIEF.md`, `PROTOCOL.md` (conventions & tournament assumptions), `MASTER_PROMPT.md` |
