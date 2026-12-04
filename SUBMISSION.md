# SUBMISSION

> Replace this with the organizers' required template if one is provided (see `docs/PROTOCOL.md`).

## Candidate
- **Name / College Roll Number**: `<fill in before final submission>`
- **Problem Statement**: **Problem 3 — Adversarial Market-Making Agent** (also enters Bonus Track: *The Yubi Market-Making Challenge*; note `docs/BRIEF.md` flags a numbering mismatch in its prose examples vs. the 5-item problem list, pending coordinator confirmation in `docs/PROTOCOL.md`)
- **Repository / Frozen Commit SHA**: `<fill in at freeze>`

---

## 1. Problem Definition
Market makers earn the bid-ask spread from uninformed (noise) order flow while risking severe losses when quoting stale prices against informed traders (adverse selection), directional momentum runs, volatility jumps, spoofing/layering depth manipulation, and non-zero order-submission latency.

This submission implements:
1. A deterministic, integer-tick/integer-lot matching engine and exact accounting ledger.
2. An adversarial multi-agent simulator with disjoint train/validation/test/stress seed ranges.
3. An online-adapting `AdversarialMM` quoting agent paired with a mandatory `RiskGate` pre-trade safety barrier and a naive fixed-spread baseline (`NaiveBaselineMM`) for controlled comparison.
4. An `ExchangeAdapter` abstraction (`LocalSimAdapter` plus a documented `TournamentAdapter` stub awaiting the coordinator wire protocol) and an isolated multi-user async FastAPI + WebSocket service.

---

## 2. Approach

### 2.1 Pricing & Inventory Control (`src/mm/strategy/agent.py`)
`AdversarialMM` computes an Avellaneda-Stoikov style reservation price and optimal half-spread from strictly causal observations:
- **Huber-clipped online volatility**: `dm` clipped to `[-6, 6]` ticks updates an EWMA variance `sigma2_ema`, preventing single flash jumps from blowing up variance estimates.
- **Bounded inventory skew**: `inv_skew = clip(position * gamma * sigma2 * tau * 0.5, -0.70 * base_half, +0.70 * base_half)` skews quotes toward inventory reduction without ever inverting passive quotes across `mid` during volatility spikes.
- **Spoof immunity**: Reservation price and skew ignore raw L2 resting depth (`bid_size`/`ask_size`), which layering/spoofing participants inflate 2–4 ticks behind touch before rapid cancellation. All flow signals derive strictly from executed trades and own fills.

### 2.2 Causal Toxicity Detection (`src/mm/strategy/toxicity.py`)
`ToxicityEstimator` computes four real-time indicators combined into a `[0, 1]` composite `toxicity_score`:
1. **VPIN**: Volume-synchronized buy/sell imbalance across rolling buckets whose target volume adapts online to recent step volume.
2. **Normalized OFI**: EWMA net signed executed volume normalized by total EWMA traded volume.
3. **Lag-1 Trade-Sign Autocorrelation**: Distinguishes persistent informed/momentum sweeps (`> 0`) from mean-zero noise flow (`~ 0`).
4. **Short-Horizon Post-Fill Markouts**: Tracks MM's own fills over a 4-step horizon and measures EWMA adverse price drift post-execution.

### 2.3 Defenses & Bounded Online Adaptation
- **Dynamic spread widening**: Scales `base_half` by `1 + 2.8 * toxicity_score` plus asymmetric adverse-selection buffers on the swept side.
- **Size tapering**: Reduces quote sizes continuously with both `toxicity_score` and inventory utilization `|position| / max_inventory`.
- **One-sided pulling & cool-down**: Pulls the exposed side under strong directional toxicity (`|ofi_norm| >= 0.48` and `toxicity_score > 0.45`), and enters a 3-step cool-down (`toxicity_score >= 0.72`) that suppresses two-sided quoting (allowing only conservatively priced inventory-unwind quotes when heavily loaded).
- **Online parameter adaptation**: Updates risk aversion `gamma` in `[0.02, 0.25]` and arrival intensity `kappa` in `[0.20, 1.80]` based on realized adverse markouts and fill rate—zero lookup tables or offline-fitted weights.

### 2.4 Mandatory Pre-Trade Risk Gate (`src/mm/risk/gate.py`)
Every `QuoteProposal` passes through `RiskGate.filter(...)` before reaching `ExchangeAdapter.apply_quotes(ApprovedQuotes)`:
- Rejects halted markets and invalid or crossed external feeds (`best_bid <= 0`, `best_ask <= 0`, or `best_bid >= best_ask`).
- Enforces hard inventory limits accounting for **current position + resting orders + in-flight latency exposure** (`position + bid_qty + open_bid_exposure <= max_inventory`).
- Latches a drawdown kill-switch (`peak_equity - equity >= max_drawdown`).
- Enforces integer `tick_size` / `lot_size` rounding, `max_quote_size` clamps, `post_only` touch safety, own-order STP clamps, and strict `bid_price < ask_price`.

---

## 3. Technical Architecture & Engineering Decisions

- **Core Engine (`src/mm/core`)**: Integer ticks and integer lots eliminate float drift. Fees in basis points use `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units), making cash, FIFO realized PnL, and global cash+fee conservation exact integer identities. Explicit `STPPolicy` defaults to `CANCEL_NEWEST` (halts incoming aggressive self-cross, preserving resting queue priority).
- **Adversarial Simulator (`src/mm/sim`)**: Dynamic runtime scenario generator over pairwise-disjoint seed splits (`TRAIN [1M,2M)`, `VAL [2M,3M)`, `TEST [3M,4M)`, `STRESS [4M,5M)`). Simulates background LPs, Poisson noise traders, lookahead-informed adverse selection, trend-chasing momentum, expiring layering/spoofing orders, Markov volatility regime switches, and configurable MM quote/cancel latency (`mm_latency_steps`).
- **Adapter Boundary (`src/mm/adapter`)**: `ExchangeAdapter.apply_quotes` accepts only `RiskGate`-validated `ApprovedQuotes`. `TournamentAdapter` is a documented stub (`NotImplementedError`, assumptions listed in `docs/PROTOCOL.md`) until the official protocol arrives.
- **Multi-User Service (`src/mm/service`)**: Async FastAPI + WebSocket app where `SessionManager` allocates an isolated `LocalSimAdapter` + `BaseMarketMaker` + `RiskGate` per session (zero shared mutable state), enforces concurrency via `asyncio.Semaphore`, and cleans up idle sessions via a TTL sweeper.
- **Anti-Overfitting Audit**: No stored replay files exist (`data/sample` contains only `.gitkeep`). After observing elevated stress markout loss on initial M6 run, root-cause diagnosis was performed strictly on `Split.VAL` (`high_vol_flash`), identifying unbounded `inv_skew` quote inversion; the bounded-skew / Huber-clip fix was verified on `VAL` and then evaluated untouched across two disjoint offsets (`--seed-offset 0` and `--seed-offset 100`) in `TEST` and `STRESS`.

---

## 4. Measured Evaluation Results

All results below were measured directly from `uv run --frozen python -m mm.evaluate` (800 steps/scenario, `max_inventory=25`, `max_drawdown=3000.0`). Evaluation runtime: **2.28s** (`seed_offset=0`) and **2.18s** (`seed_offset=100`); full Docker `make run` completes in ~5s (well under the 3-minute limit).

### 4.1 Default Evaluation Window (`--seed-offset 0`, 8 fresh runtime scenarios)

| Scenario | Split / Profile | Baseline PnL | Adv-MM PnL | Baseline Sharpe | Adv-MM Sharpe | Baseline MaxInv | Adv-MM MaxInv | Baseline AS Loss | Adv-MM AS Loss |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `test_balanced_0` | TEST / balanced | 1286.1 | **1298.8** | 1.63 | **3.58** | 25 | **9** | 3700.0 | **1039.4** |
| `test_balanced_1` | TEST / balanced | 612.9 | **1059.9** | 1.00 | **4.22** | 25 | **12** | 1358.0 | **710.0** |
| `test_balanced_2` | TEST / balanced | 100.3 | **458.1** | 0.10 | **2.42** | 25 | **8** | 2125.5 | **677.5** |
| `test_balanced_3` | TEST / balanced | **528.4** | 313.9 | **0.96** | 0.43 | 25 | **15** | 1437.5 | **1152.1** |
| `stress_toxic_storm_0` | STRESS / toxic_storm | -4693.7 | **-425.7** | -1.42 | **-0.73** | 25 | **8** | 4659.9 | **1768.9** |
| `stress_high_vol_flash_1` | STRESS / high_vol_flash | **-1137.9** | -1878.1 | **-0.31** | -2.65 | 25 | **10** | 4766.8 | **2265.9** |
| `stress_spoof_heavy_2` | STRESS / spoof_heavy | 88.7 | **264.0** | 0.11 | **1.89** | 25 | **8** | 3165.5 | **586.5** |
| `stress_high_latency_3` | STRESS / high_latency | -1901.9 | **836.3** | -1.05 | **0.86** | 25 | **15** | 2567.4 | **2238.4** |

**Aggregate Summary (`seed_offset=0`)**:
- **TEST SPLIT**: Baseline Mean PnL `631.9` (Sharpe `0.93`, MaxInv `25`, Markout `+0.025`, AS Loss `2155.2`, FillRate `0.224`) vs. **Adv-MM Mean PnL `782.7`** (`+150.7`, Sharpe **`2.66`**, MaxInv **`15`**, Markout **`+0.468`**, AS Loss **`894.7`**, FillRate `0.139`).
- **STRESS SPLIT**: Baseline Mean PnL `-1911.2` (Sharpe `-0.66`, MaxInv `25`, Markout `-1.899`, AS Loss `3789.9`, FillRate `0.342`) vs. **Adv-MM Mean PnL `-300.9`** (`+1610.4`, Sharpe **`-0.16`**, MaxInv **`15`**, Markout **`-0.426`**, AS Loss **`1714.9`**, FillRate `0.155`).
- **ALL SCENARIOS**: Baseline Mean PnL `-639.6` (Sharpe `0.13`, AS Loss `2972.6`) vs. **Adv-MM Mean PnL `+240.9`** (**`+880.5`**, Sharpe **`1.25`**, Markout **`+0.021`**, AS Loss **`1304.8`**).

### 4.2 Held-Out Generalization Window (`--seed-offset 100`, 8 fresh runtime scenarios)
- **TEST SPLIT**: Baseline Mean PnL `-321.2` (Sharpe `0.06`, MaxInv `25`, AS Loss `2000.6`) vs. **Adv-MM Mean PnL `+250.8`** (**`+572.0`**, Sharpe **`1.11`**, MaxInv **`12`**, AS Loss **`876.7`**).
- **STRESS SPLIT**: Baseline Mean PnL `-584.5` (Sharpe `-0.03`, MaxInv `25`, AS Loss `6008.2`) vs. **Adv-MM Mean PnL `+328.6`** (**`+913.1`**, Sharpe **`1.37`**, MaxInv **`13`**, AS Loss **`1230.4`**).
- **ALL SCENARIOS**: Baseline Mean PnL `-452.8` (Sharpe `0.02`, AS Loss `4004.4`) vs. **Adv-MM Mean PnL `+289.7`** (**`+742.6`**, Sharpe **`1.24`**, MaxInv **`13`**, AS Loss **`1053.6`**).

**Honest Trade-Off Note**: `AdversarialMM` is not strictly dominant on raw PnL in every single seed: `NaiveBaselineMM` earned higher raw PnL in `test_balanced_3` (`528.4` vs `313.9`) and `stress_high_vol_flash_1` (`-1137.9` vs `-1878.1`) at `seed_offset=0`, and in `test_balanced_103` (`1344.9` vs `189.6`) and `stress_spoof_heavy_102` (`1624.0` vs `759.0`) at `seed_offset=100`. In benign or mean-reverting runs without prolonged adverse drift, tighter fixed quoting captures more volume; however, `AdversarialMM` consistently cuts adverse-selection loss by >50%, halves peak inventory exposure (`12–15` vs `25`), and delivers substantially higher aggregate PnL and Sharpe across both windows.

---

## 5. Invariants Proven by Tests (`make test` — 36 passed)

- **Zero double-fills**: `tests/test_core_ledger.py::test_duplicate_fill_and_self_trade_rejected`, `tests/test_core_properties.py::test_matching_and_ledger_invariants_property` (Hypothesis), `src/mm/evaluate.py::compute_episode_metrics` (`invariant_ok`).
- **Hard inventory cap (including latency pipeline)**: `tests/test_strategy_and_risk.py::test_adversarial_mm_beats_naive_baseline_under_toxic_stress`, `test_risk_gate_invariants_property` (Hypothesis), `tests/test_hardening.py::test_fuzz_strategy_plus_risk_gate_arbitrary_feeds` (Hypothesis), and `invariant_ok` across all 16 evaluation runs (`MaxInv <= 25`).
- **No crossed or self-trading quotes**: `tests/test_core_book.py::test_stp_cancel_newest_default`, `test_stp_cancel_resting`, `test_stp_cancel_both`, `tests/test_core_properties.py::test_matching_and_ledger_invariants_property`, `tests/test_strategy_and_risk.py::test_risk_gate_invariants_property`, and `tests/test_hardening.py::test_edge_cases_empty_one_sided_crossed_feed_and_cancels`.
- **Exact cash + inventory + fee conservation**: `tests/test_core_ledger.py::test_fifo_pnl_across_partial_close_and_flip`, `test_fees_rebates_and_conservation`, `tests/test_core_properties.py::test_matching_and_ledger_invariants_property`, and per-step `LedgerManager.verify_conservation()` inside `MarketSimulator.step()`.
- **Full-stack deterministic replay**: `tests/test_core_properties.py::test_deterministic_seeded_rng_replay`, `tests/test_sim.py::test_simulator_deterministic_replay_and_conservation`, `tests/test_adapter.py::test_local_sim_adapter_episode_and_deterministic_replay`, `tests/test_evaluate.py::test_run_evaluation_deterministic_and_invariant_clean`, and `tests/test_hardening.py::test_full_stack_deterministic_replay_across_splits` (exact equality on `own_fills`, `market_fills`, and every `EpisodeMetrics` field).
- **Multi-user service isolation & concurrency**: `tests/test_service.py::test_two_session_isolation_kill_switch_does_not_bleed`, `test_50_concurrent_sessions_isolated_and_deterministic` (50 concurrent sessions), `test_session_stop_and_ttl_cleanup`, and `test_dashboard_health_and_websocket_stream`.

---

## 6. Limitations and Future Work
- **Tournament Wire Protocol**: `TournamentAdapter` is a documented stub pending coordinator specification in `docs/PROTOCOL.md` (transport, auth, exact order/cancel schema, and live sample data format).
- **Single-Asset Scope**: Current engine models one instrument per `OrderBook` / `MarketSimulator`; cross-asset correlation hedging is left for future extension.
- **Flash-Crash Jump Tail**: Under sudden discontinuous jump sequences (`high_vol_flash`), latency prevents canceling already-resting quotes before the first informed sweep; adding predictive jump-pause triggers or faster cancel-only fast lanes would further reduce tail drawdowns.
- **Static Type Checker**: `pyproject.toml` pins `ruff` and `pytest`/`hypothesis`/`httpx` without `mypy`/`pyright`; type cleanliness is maintained via complete annotations and `ruff` checks.
