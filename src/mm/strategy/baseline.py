"""Naive symmetric fixed-spread baseline market maker for comparison."""
from __future__ import annotations

from mm.strategy.base import BaseMarketMaker, MarketObservation, QuoteProposal


class NaiveBaselineMM(BaseMarketMaker):
    """Symmetric fixed-spread quoter without toxicity defenses or inventory skew."""

    def __init__(
        self,
        half_spread_ticks: float = 2.0,
        quote_size: int = 3,
        fallback_mid: float = 10_000.0,
    ) -> None:
        self.half_spread_ticks = half_spread_ticks
        self.quote_size = quote_size
        self.fallback_mid = fallback_mid
        self._last_mid: float = fallback_mid

    def reset(self) -> None:
        self._last_mid = self.fallback_mid

    def on_step(self, obs: MarketObservation) -> QuoteProposal:
        if obs.halted:
            return QuoteProposal(None, 0.0, None, 0.0, reason="halted")

        snap = obs.snapshot
        bb, ba = snap.best_bid, snap.best_ask
        invalid_feed = (
            (bb is not None and bb <= 0)
            or (ba is not None and ba <= 0)
            or (bb is not None and ba is not None and bb >= ba)
        )
        if invalid_feed:
            mid = self._last_mid
        elif bb is not None and ba is not None:
            mid = 0.5 * (bb + ba)
        elif bb is not None:
            mid = float(bb) + self.half_spread_ticks
        elif ba is not None:
            mid = float(ba) - self.half_spread_ticks
        else:
            mid = self._last_mid

        self._last_mid = mid
        return QuoteProposal(
            bid_price=mid - self.half_spread_ticks,
            bid_qty=float(self.quote_size),
            ask_price=mid + self.half_spread_ticks,
            ask_qty=float(self.quote_size),
            post_only=True,
            reason="baseline_symmetric",
        )
