# Yubi Challenge - Problem 3: Adversarial Market-Making Agent

> Status: M0 scaffold. The evaluation harness is a stub until milestone M6.

## Run (single command)
```bash
make run          # builds the pinned Docker image and runs the end-to-end evaluation (< 3 min)
```
Without Docker:
```bash
uv sync --frozen && uv run --frozen python -m mm.evaluate
```

## Test
```bash
make test         # unit, edge-case, property-based and invariant tests
make lint
```

## Architecture (execution flow)
```
Exchange adapter -> market data / fills -> Strategy engine -> Risk gate -> Quotes out (via adapter)
 (LocalSim or        (order book,           (reservation price,   (inventory cap,
  Tournament)         trades)                toxicity detector,    loss limit, no crossed
                                             spread/size logic)    or self-trading quotes)

Multi-user service: each session owns an isolated simulator + agent instance
(FastAPI + WebSocket, semaphore-limited concurrency).
```

| Package | Responsibility |
|---|---|
| `src/mm/core` | order book, matching engine, ledger (pure, deterministic) |
| `src/mm/sim` | toxic-flow market simulator (noise, informed, momentum, spoofing) |
| `src/mm/strategy` | pricing, toxicity detection, defenses, online adaptation |
| `src/mm/risk` | hard-limit gate between strategy and exchange |
| `src/mm/adapter` | ExchangeAdapter interface, LocalSim and Tournament implementations |
| `src/mm/service` | multi-user async API and live dashboard |
| `tests/` | unit, edge-case, property, invariant, load tests |

See `docs/BRIEF.md` (official brief), `docs/PROTOCOL.md` (exchange protocol) and `HANDOFF.md` (current progress).
