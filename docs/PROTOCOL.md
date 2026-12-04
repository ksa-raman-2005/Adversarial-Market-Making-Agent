# Tournament / Exchange Protocol

STATUS: NOT RECEIVED from the coordinator yet.

Until this file is filled in, build behind `src/mm/adapter` (ExchangeAdapter interface) with a
LocalSimAdapter. Document every assumption about the tournament interface here, and make the
TournamentAdapter trivial to swap in.

Questions sent to coordinator:
- Message format and transport for quotes, fills, market data (REST / WebSocket / gym-style)?
- Tick size, lot size, price/size limits, order types, cancel semantics?
- Format of the "sample evaluation data"?
- Required SUBMISSION.md template?
- Language/runtime restrictions?
- Confirmed official problem identifier and title?
