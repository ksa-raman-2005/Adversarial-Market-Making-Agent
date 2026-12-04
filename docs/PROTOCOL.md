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

Questions sent to coordinator:
- Message format and transport for quotes, fills, market data (REST / WebSocket / gym-style)?
- Tick size, lot size, price/size limits, order types, cancel semantics?
- Format of the "sample evaluation data"?
- Required SUBMISSION.md template?
- Language/runtime restrictions?
- Confirmed official problem identifier and title?
