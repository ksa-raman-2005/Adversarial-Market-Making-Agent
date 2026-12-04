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
        if snap.mid_ticks is not None:
            mid = snap.mid_ticks
        elif snap.best_bid is not None:
            mid = float(snap.best_bid) + self.half_spread_ticks
        elif snap.best_ask is not None:
            mid = float(snap.best_ask) - self.half_spread_ticks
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
