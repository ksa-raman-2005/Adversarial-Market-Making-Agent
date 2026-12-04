# SUBMISSION

**Submission Header:** Problem 3 - Adversarial Market-Making Agent (Yubi Market-Making Challenge)  
**Candidate Name:** C.K.S.A. Hemanth Raman  
**Institution & Roll Identifier:** VIT-AP University | 23BCE9707  
**GitHub Repository Link:** https://github.com/ksa-raman-2005/Adversarial-Market-Making-Agent  
**Target Commit Hash:** 4f636f052ee079ab80996a459dee827445f849d6

---

## 1. Problem Definition
Market makers earn spreads from uninformed flow while risking adverse selection when informed traders pick off stale quotes around latent price jumps, momentum runs, spoofing/layering depth manipulation, and quote latency. The system must maximize risk-adjusted PnL across out-of-sample, stress, and multi-user workloads while guaranteeing strict inventory, conservation, and matching invariants.

## 2. Solution Approach with Use Case
**User Workflow:**
1. Run `make run` to build the pinned Docker container and benchmark `AdversarialMM` vs. `NaiveBaselineMM` across 8 fresh runtime-generated `TEST` and `STRESS` scenarios.
2. Launch `uvicorn mm.service.app:app` for multi-user runs: create isolated sessions (`POST /sessions`), start/stop execution, and stream live quotes, fills, inventory, and equity over WebSockets (`/`).
3. Swap `LocalSimAdapter` for `TournamentAdapter` behind `ExchangeAdapter` once `docs/PROTOCOL.md` is finalized.

**Decision Trade-Off:** Rather than fixed-spread quoting (vulnerable to adverse sweeps) or L2 depth-imbalance skewing (vulnerable to spoofing), the agent adapts spread, size, and quote pulling strictly from executed trade toxicity and bounded inventory skew.

## 3. User Interface Design
- **CLI Evaluator (`src/mm/evaluate.py`):** Prints per-scenario and split-level tables (PnL, Sharpe, MaxInv, MaxDD, Markout, AS Loss, FillRate, Invariant status).
- **Web Dashboard (`GET /`, `WS /ws/sessions/{id}`):** Single-page UI to configure split/agent/steps/delay, control runs, and view live quotes, fills, inventory, equity, and regime transitions.

## 4. System Architecture & Technical Approach
Architecture enforces `ExchangeAdapter` → `BaseMarketMaker` → `RiskGate` → `ExchangeAdapter.apply_quotes(ApprovedQuotes)`.

- **Pricing & Defenses (`AdversarialMM`):** Estimates Huber-clipped EWMA variance $\hat{\sigma}_t^2$ (`dm` in `[-6, 6]`), computes Avellaneda-Stoikov half-spread $h_t = \frac{1}{2}\gamma_t\hat{\sigma}_t^2\tau + \frac{1}{\gamma_t}\ln(1+\gamma_t/\kappa_t)$ scaled by $(1 + 2.8\cdot\text{tox}_t)$, caps inventory skew at $0.70\cdot h_{\text{base}}$, tapers quote sizes, pulls exposed quotes under directional flow (`|ofi| >= 0.48`), triggers a 3-step cool-down (`tox >= 0.72`), and adapts `gamma` (`[0.02, 0.25]`) and `kappa` (`[0.20, 1.80]`) online. Toxicity combines volume-synchronized `VPIN`, `OFI`, lag-1 sign autocorrelation, and 4-step post-fill markouts.
- **Primitives & Data Structures:** Integer ticks/lots (`FEE_SCALE = 10_000`) and FIFO lot queues preserve exact cash conservation. `OrderBook` pairs `bisect` price lists with `deque` level queues ($O(1)$ FIFO/cancel). `numpy` (`PCG64`) handles simulation; `FastAPI` + `asyncio.Semaphore` isolate user sessions.

## 5. Invariants, Concurrency & Edge Conditions
- **Guaranteed Invariants:** Zero double-fills; exact cash+inventory+fee conservation (`verify_conservation`); explicit STP (`STPPolicy.CANCEL_NEWEST` default, preserving resting queue priority); non-crossed books (`best_bid < best_ask`); hard inventory cap covering `position + resting + in-flight` exposure; deterministic replay from SHA-256 seeds.
- **Targeted Tests (`make test`, 36 passed):** Hypothesis property/fuzz tests covering empty, one-sided, crossed, and non-positive feeds; unknown/canceled/already-filled ID cancels; tick/lot rounding; drawdown kill-switch; halt/resume recovery; two-session kill-switch isolation; and a **50-concurrent-session load test**.

## 6. Empirical Benchmarks & Performance Metrics
Fresh-clone Docker `make run` completed in **37.56s** total (build `34.3s`, eval **2.30s**; 800 steps/scenario, `max_inventory=25`, `max_drawdown=3000.0`, maker `-1` / taker `+3` bps, `mm_latency_steps=1..3`, disjoint `TEST` `[3M,4M)` & `STRESS` `[4M,5M)` seeds):
- **Default (`--seed-offset 0`):**
  - `TEST`: Baseline Mean PnL `631.9` (Sharpe `0.93`, MaxInv `25`, AS Loss `2155.2`) vs. **Adv-MM `782.7`** (`+150.7`, Sharpe **`2.66`**, MaxInv **`15`**, AS Loss **`894.7`**).
  - `STRESS`: Baseline Mean PnL `-1911.2` (Sharpe `-0.66`, AS Loss `3789.9`) vs. **Adv-MM `-300.9`** (`+1610.4`, Sharpe **`-0.16`**, MaxInv **`15`**, AS Loss **`1714.9`**).
  - `ALL`: Baseline `-639.6` (Sharpe `0.13`, AS Loss `2972.6`) vs. **Adv-MM `+240.9`** (`+880.5`, Sharpe **`1.25`**, AS Loss **`1304.8`**).
- **Held-Out Window (`--seed-offset 100`, 2.18s):** Baseline Mean PnL `-452.8` (Sharpe `0.02`, AS Loss `4004.4`) vs. **Adv-MM `+289.7`** (`+742.6`, Sharpe **`1.24`**, MaxInv **`13`**, AS Loss **`1053.6`**).

## 7. Trade-Off Analysis & Scalability Limits
- **Trade-Offs:** Toxicity widening reduces fill rate (`0.139` vs `0.224` on `TEST`) and trailed `NaiveBaselineMM` on single benign/flash seeds (`test_balanced_3`: `313.9` vs `528.4`; `stress_high_vol_flash_1`: `-1878.1` vs `-1137.9`), while halving adverse-selection loss and drawdown overall.
- **10× Scale Bottlenecks:** Python per-step allocation and single-process `asyncio` GIL cap throughput (~10–15k steps/s). At 10× scale, move `OrderBook`/`MatchingEngine` to Cython/Rust and shard sessions across multi-process workers behind Redis routing.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools:** Antigravity IDE assistant (Gemini) for scaffolding, test generation, and debugging.
- **Bugs Diagnosed & Fixed:**
  1. *Latency Inventory Breach:* `RiskGate` initially checked only `position + bid_qty`, allowing resting plus in-flight orders under `mm_latency_steps >= 1` to push `position` to `27 > 25`. Fixed via `MarketSimulator.pending_exposure()`.
  2. *Volatility-Spike Quote Inversion:* Unbounded `pos * gamma * sigma2 * tau` skew inverted passive quotes across `mid` on `VAL` `high_vol_flash` jumps. Fixed via Huber-clipped `dm` (`[-6, 6]`) and `0.70 * base_half` skew cap.
