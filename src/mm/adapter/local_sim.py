"""LocalSimAdapter wrapping MarketSimulator behind the ExchangeAdapter contract."""
from __future__ import annotations

from mm.adapter.interface import AdapterStepUpdate, ExchangeAdapter
from mm.core.types import OrderType, Side, STPPolicy
from mm.risk.gate import ApprovedQuotes
from mm.sim.market import MarketSimulator, make_mm_quote_actions
from mm.sim.scenarios import ScenarioConfig


class LocalSimAdapter(ExchangeAdapter):
    """In-process deterministic simulator adapter implementing ExchangeAdapter."""

    def __init__(
        self,
        config: ScenarioConfig,
        trader_id: str = "mm",
        stp_policy: STPPolicy = STPPolicy.CANCEL_NEWEST,
    ) -> None:
        self.config = config
        self.trader_id = trader_id
        self.stp_policy = stp_policy
        self.sim: MarketSimulator = MarketSimulator(
            config=config, mm_trader_id=trader_id, stp_policy=stp_policy
        )
        self._last_market_fills = ()
        self._last_own_fills = ()
        self._last_regime = config.initial_regime.value

    def reset(self) -> AdapterStepUpdate:
        self.sim = MarketSimulator(
            config=self.config, mm_trader_id=self.trader_id, stp_policy=self.stp_policy
        )
        self._last_market_fills = ()
        self._last_own_fills = ()
        self._last_regime = self.config.initial_regime.value
        return self.current_state()

    def apply_quotes(self, quotes: ApprovedQuotes) -> AdapterStepUpdate:
        if not isinstance(quotes, ApprovedQuotes):
            raise TypeError(
                "LocalSimAdapter.apply_quotes requires RiskGate-validated ApprovedQuotes."
            )

        order_type = OrderType.POST_ONLY if quotes.post_only else OrderType.LIMIT
        if quotes.cancel_all:
            actions = make_mm_quote_actions(
                trader_id=self.trader_id,
                bid_price=quotes.bid_price,
                bid_qty=quotes.bid_qty,
                ask_price=quotes.ask_price,
                ask_qty=quotes.ask_qty,
                order_type=order_type,
            )
        else:
            actions = []

        step_res = self.sim.step(actions)
        self._last_market_fills = step_res.fills
        self._last_own_fills = step_res.mm_fills
        self._last_regime = step_res.regime.value
        return self._build_state(
            snapshot=step_res.snapshot,
            mark_price=step_res.mark_price,
            halted=step_res.halted,
        )

    def cancel_all(self) -> None:
        self.sim.engine.cancel_all(self.trader_id)

    def current_state(self) -> AdapterStepUpdate:
        snap = self.sim.current_snapshot(depth=5)
        mark = self.sim.current_mark_price()
        return self._build_state(snapshot=snap, mark_price=mark, halted=self.sim.halted)

    def _build_state(self, snapshot, mark_price: float, halted: bool) -> AdapterStepUpdate:
        acct = self.sim.ledger.accounts[self.trader_id]
        bid_exp, ask_exp = self.sim.pending_exposure(self.trader_id)
        resting = self.sim.engine.book.get_trader_orders(self.trader_id)
        resting_bids = tuple(
            o.price for o in resting if o.side is Side.BUY and o.price is not None
        )
        resting_asks = tuple(
            o.price for o in resting if o.side is Side.SELL and o.price is not None
        )
        return AdapterStepUpdate(
            step=self.sim.step_idx,
            snapshot=snapshot,
            market_fills=self._last_market_fills,
            own_fills=self._last_own_fills,
            position=acct.position,
            cash=acct.cash,
            equity=acct.total_pnl(mark_price),
            mark_price=mark_price,
            halted=halted,
            open_bid_exposure=bid_exp,
            open_ask_exposure=ask_exp,
            own_resting_bids=resting_bids,
            own_resting_asks=resting_asks,
            done=self.sim.step_idx >= self.config.steps,
            regime=self._last_regime,
        )
