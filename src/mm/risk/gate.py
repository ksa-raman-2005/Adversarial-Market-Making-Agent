"""Pre-trade risk gate enforcing inventory caps, drawdown stop, rounding, and no-cross/STP."""
from __future__ import annotations

import math
from dataclasses import dataclass

from mm.core.types import BookSnapshot
from mm.strategy.base import QuoteProposal


@dataclass(frozen=True, slots=True)
class RiskConfig:
    """Hard risk limits and tick/lot constraints enforced before exchange submission."""

    max_inventory: int = 25
    max_drawdown: float = 500.0
    tick_size: int = 1
    lot_size: int = 1
    max_quote_size: int = 10
    min_price_ticks: int = 1
    min_spread_ticks: int = 1


@dataclass(frozen=True, slots=True)
class ApprovedQuotes:
    """Validated integer-tick, integer-lot quotes ready for exchange submission."""

    bid_price: int | None
    bid_qty: int
    ask_price: int | None
    ask_qty: int
    post_only: bool
    cancel_all: bool = True
    clipped_reasons: tuple[str, ...] = ()
    kill_switch_active: bool = False


class RiskGate:
    """Mandatory pre-trade safety barrier between strategy output and ExchangeAdapter."""

    def __init__(self, config: RiskConfig | None = None) -> None:
        self.cfg = config if config is not None else RiskConfig()
        if self.cfg.max_inventory <= 0:
            raise ValueError("max_inventory must be > 0")
        if self.cfg.max_drawdown <= 0:
            raise ValueError("max_drawdown must be > 0")
        if self.cfg.tick_size <= 0 or self.cfg.lot_size <= 0:
            raise ValueError("tick_size and lot_size must be positive integers")

        self.peak_equity: float = 0.0
        self.kill_switch_active: bool = False

    def reset(self, initial_equity: float = 0.0) -> None:
        """Reset peak equity tracking and kill-switch for a new episode."""
        self.peak_equity = initial_equity
        self.kill_switch_active = False

    def filter(
        self,
        proposal: QuoteProposal,
        position: int,
        equity: float,
        snapshot: BookSnapshot,
        halted: bool = False,
        own_resting_bids: tuple[int, ...] = (),
        own_resting_asks: tuple[int, ...] = (),
        open_bid_exposure: int = 0,
        open_ask_exposure: int = 0,
    ) -> ApprovedQuotes:
        """Enforce all hard risk invariants on a strategy QuoteProposal."""
        reasons: list[str] = []

        if equity > self.peak_equity:
            self.peak_equity = equity
        drawdown = self.peak_equity - equity
        if drawdown >= self.cfg.max_drawdown:
            self.kill_switch_active = True
            reasons.append("drawdown_kill_switch")

        if halted:
            reasons.append("market_halted")
            return ApprovedQuotes(
                bid_price=None,
                bid_qty=0,
                ask_price=None,
                ask_qty=0,
                post_only=proposal.post_only,
                cancel_all=True,
                clipped_reasons=tuple(reasons),
                kill_switch_active=self.kill_switch_active,
            )

        if self.kill_switch_active:
            return ApprovedQuotes(
                bid_price=None,
                bid_qty=0,
                ask_price=None,
                ask_qty=0,
                post_only=proposal.post_only,
                cancel_all=True,
                clipped_reasons=tuple(reasons) or ("drawdown_kill_switch",),
                kill_switch_active=True,
            )

        invalid_bid = snapshot.best_bid is not None and snapshot.best_bid <= 0
        invalid_ask = snapshot.best_ask is not None and snapshot.best_ask <= 0
        crossed_feed = (
            snapshot.best_bid is not None
            and snapshot.best_ask is not None
            and snapshot.best_bid >= snapshot.best_ask
        )
        if invalid_bid or invalid_ask or crossed_feed:
            reasons.append("invalid_or_crossed_feed")
            return ApprovedQuotes(
                bid_price=None,
                bid_qty=0,
                ask_price=None,
                ask_qty=0,
                post_only=proposal.post_only,
                cancel_all=True,
                clipped_reasons=tuple(reasons),
                kill_switch_active=False,
            )

        # 1. Tick and lot rounding.
        bid_p = self._round_bid_price(proposal.bid_price)
        ask_p = self._round_ask_price(proposal.ask_price)
        bid_q = self._round_qty(proposal.bid_qty)
        ask_q = self._round_qty(proposal.ask_qty)

        if bid_p is None or bid_q <= 0:
            bid_p, bid_q = None, 0
        if ask_p is None or ask_q <= 0:
            ask_p, ask_q = None, 0

        # 2. Hard inventory cap clamping (accounts for resting + in-flight exposure).
        buy_headroom = max(0, self.cfg.max_inventory - (position + max(0, open_bid_exposure)))
        sell_headroom = max(0, self.cfg.max_inventory + (position - max(0, open_ask_exposure)))
        if bid_q > buy_headroom:
            bid_q = self._round_qty(float(buy_headroom))
            reasons.append("inventory_cap_bid")
            if bid_q <= 0:
                bid_p, bid_q = None, 0
        if ask_q > sell_headroom:
            ask_q = self._round_qty(float(sell_headroom))
            reasons.append("inventory_cap_ask")
            if ask_q <= 0:
                ask_p, ask_q = None, 0

        # 3. Post-only / external touch protection (avoid crossing existing book).
        if proposal.post_only:
            if bid_p is not None and snapshot.best_ask is not None and bid_p >= snapshot.best_ask:
                clamped = self._round_bid_price(float(snapshot.best_ask - self.cfg.tick_size))
                if clamped is None:
                    bid_p, bid_q = None, 0
                else:
                    bid_p = clamped
                reasons.append("post_only_clamp_bid")
            if ask_p is not None and snapshot.best_bid is not None and ask_p <= snapshot.best_bid:
                clamped = self._round_ask_price(float(snapshot.best_bid + self.cfg.tick_size))
                if clamped is None:
                    ask_p, ask_q = None, 0
                else:
                    ask_p = clamped
                reasons.append("post_only_clamp_ask")

        # 4. Self-trade prevention against any non-canceled own resting orders.
        if bid_p is not None and own_resting_asks:
            min_own_ask = min(own_resting_asks)
            if bid_p >= min_own_ask:
                clamped = self._round_bid_price(float(min_own_ask - self.cfg.tick_size))
                if clamped is None:
                    bid_p, bid_q = None, 0
                else:
                    bid_p = clamped
                reasons.append("stp_clamp_bid")
        if ask_p is not None and own_resting_bids:
            max_own_bid = max(own_resting_bids)
            if ask_p <= max_own_bid:
                clamped = self._round_ask_price(float(max_own_bid + self.cfg.tick_size))
                if clamped is None:
                    ask_p, ask_q = None, 0
                else:
                    ask_p = clamped
                reasons.append("stp_clamp_ask")

        # 5. Guarantee quotes are never crossed: bid_price < ask_price.
        tick = self.cfg.tick_size
        raw_gap = max(tick, self.cfg.min_spread_ticks)
        min_gap = ((raw_gap + tick - 1) // tick) * tick
        if bid_p is not None and ask_p is not None and bid_p + min_gap > ask_p:
            reasons.append("uncross_quotes")
            if (
                proposal.post_only
                and snapshot.best_bid is not None
                and snapshot.best_ask is not None
            ):
                # Suppress less-urgent side if clamping against tight touch caused a cross.
                if position >= 0:
                    bid_p, bid_q = None, 0
                else:
                    ask_p, ask_q = None, 0
            else:
                ask_p = bid_p + min_gap

        return ApprovedQuotes(
            bid_price=bid_p,
            bid_qty=bid_q,
            ask_price=ask_p,
            ask_qty=ask_q,
            post_only=proposal.post_only,
            cancel_all=True,
            clipped_reasons=tuple(reasons),
            kill_switch_active=False,
        )

    def _round_bid_price(self, price: float | None) -> int | None:
        if price is None or not math.isfinite(price):
            return None
        tick = self.cfg.tick_size
        rounded = int(math.floor(price / tick)) * tick
        if rounded < self.cfg.min_price_ticks:
            return None
        return rounded

    def _round_ask_price(self, price: float | None) -> int | None:
        if price is None or not math.isfinite(price):
            return None
        tick = self.cfg.tick_size
        min_valid = ((self.cfg.min_price_ticks + tick - 1) // tick) * tick
        rounded = int(math.ceil(price / tick)) * tick
        if rounded < min_valid:
            return min_valid
        return rounded

    def _round_qty(self, qty: float) -> int:
        if not math.isfinite(qty) or qty <= 0:
            return 0
        lot = self.cfg.lot_size
        clipped = min(qty, float(self.cfg.max_quote_size))
        return max(0, (int(math.floor(clipped)) // lot) * lot)
