# Tournament / Exchange Protocol

STATUS: NOT RECEIVED from the coordinator yet.

Until this file is filled in, build behind `src/mm/adapter` (ExchangeAdapter interface) with a
LocalSimAdapter. Document every assumption about the tournament interface here, and make the
TournamentAdapter trivial to swap in.

## Core Engine Conventions & Assumptions (M1)
- **Price & Size Units**: Strictly integer ticks (`price: int > 0`) and integer lots (`qty: int > 0`).
- **Fee Accounting**: `FEE_SCALE = 10_000` (1 tick-lot = 10,000 bps-units), so maker/taker fees in integer basis points (`fee_bps: int`) preserve exact integer cash conservation.
- **Self-Trade Prevention (STP) Policy**: Explicit `STPPolicy` enum in `src/mm/core/types.py` and `MatchingEngine`:
  - **Default**: `STPPolicy.CANCEL_NEWEST` — if an incoming aggressive order encounters a resting order with the same `trader_id`, matching halts immediately and the remaining incoming order is canceled without executing a self-trade, preserving the resting quote's FIFO queue priority.
  - Also implemented and tested: `STPPolicy.CANCEL_RESTING` and `STPPolicy.CANCEL_BOTH`.
- **Order Types**: `LIMIT`, `MARKET`, `IOC`, `POST_ONLY` (rejected if it would immediately cross the opposite touch).
- **Cancel Semantics**: Unknown or unauthorized `order_id` cancels are safe no-ops (`None`); `cancel_all(trader_id)` cancels only that trader's open orders.

## TournamentAdapter Assumptions (M4 Stub)
Because the coordinator protocol has not arrived yet, `TournamentAdapter` in
`src/mm/adapter/tournament.py` is intentionally kept as a documented stub raising
`NotImplementedError` rather than guessing wire formats. The `ExchangeAdapter` interface
(`src/mm/adapter/interface.py`) makes the following explicit assumptions:
1. **Quote Safety Boundary**: Every quote reaches the adapter strictly as `ApprovedQuotes`
   produced by `RiskGate.filter(...)` (integer ticks, integer lots, non-crossed, inventory-capped).
2. **Session Lifecycle**: An episode begins with `reset()`, iterates `apply_quotes(quotes)` per
   decision tick/event until `state.done` is true, and supports emergency `cancel_all()`.
3. **Cancel-Replace Semantics**: `cancel_all=True` cancels prior resting quotes for `trader_id`
   before resting the new two-sided `(bid, ask)` quotes (atomic or sequential cancel-then-submit).
4. **Market Data & Fill Feed**: Each update supplies an L2 `BookSnapshot` (`best_bid`, `best_ask`,
   top depth levels), recent public trade `Fill`s (for causal VPIN/OFI), and `own_fills`
   (for post-fill markout and ledger tracking), plus `halted` status.
5. **Account Sync**: The venue or local shadow ledger reports signed integer `position`, `cash`,
   `mark_price`, `equity`, and open resting order exposure.
6. **Tick/Lot & Post-Only Support**: Assumed integer `tick_size` / `lot_size` and `POST_ONLY`
   (or `LIMIT` fallback if the live exchange omits post-only flags).

Questions sent to coordinator:
- Message format and transport for quotes, fills, market data (REST / WebSocket / gym-style)?
- Tick size, lot size, price/size limits, order types, cancel semantics?
- Format of the "sample evaluation data"?
- Required SUBMISSION.md template?
- Language/runtime restrictions?
- Confirmed official problem identifier and title?
