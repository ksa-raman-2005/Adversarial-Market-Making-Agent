"""Adversarial and benign order-flow participant generators."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from mm.core.types import OrderType, Side


@dataclass(frozen=True, slots=True)
class SimOrderAction:
    """An order action emitted by a market participant or agent."""

    trader_id: str
    kind: str  # "SUBMIT", "CANCEL", "CANCEL_ALL"
    side: Side | None = None
    qty: int = 0
    price: int | None = None
    order_type: OrderType = OrderType.LIMIT
    cancel_order_id: int | None = None
    tag: str = ""


class FlowContext:
    """Read-only market state visible to simulated participant generators."""

    __slots__ = (
        "step",
        "fundamental",
        "future_fundamental",
        "best_bid",
        "best_ask",
        "mid",
        "recent_return",
    )

    def __init__(
        self,
        step: int,
        fundamental: float,
        future_fundamental: float,
        best_bid: int | None,
        best_ask: int | None,
        mid: float,
        recent_return: float,
    ) -> None:
        self.step = step
        self.fundamental = fundamental
        self.future_fundamental = future_fundamental
        self.best_bid = best_bid
        self.best_ask = best_ask
        self.mid = mid
        self.recent_return = recent_return


def generate_background_lp_actions(
    ctx: FlowContext,
    rng: np.random.Generator,
    depth_levels: int = 4,
) -> list[SimOrderAction]:
    """Maintain realistic passive background depth around the latent fundamental."""
    actions: list[SimOrderAction] = [
        SimOrderAction(trader_id="bg_lp", kind="CANCEL_ALL", tag="bg_refresh")
    ]
    fair = max(10, int(round(ctx.fundamental)))
    half_spread = int(rng.integers(3, 6))
    for lvl in range(depth_levels):
        qty_b = int(rng.integers(5, 12))
        qty_a = int(rng.integers(5, 12))
        bid_p = max(1, fair - half_spread - lvl * 2)
        ask_p = fair + half_spread + lvl * 2
        actions.append(
            SimOrderAction(
                trader_id="bg_lp",
                kind="SUBMIT",
                side=Side.BUY,
                qty=qty_b,
                price=bid_p,
                order_type=OrderType.POST_ONLY,
                tag="bg_lp",
            )
        )
        actions.append(
            SimOrderAction(
                trader_id="bg_lp",
                kind="SUBMIT",
                side=Side.SELL,
                qty=qty_a,
                price=ask_p,
                order_type=OrderType.POST_ONLY,
                tag="bg_lp",
            )
        )
    return actions


def generate_noise_actions(
    ctx: FlowContext,
    rng: np.random.Generator,
    expected_count: float,
) -> list[SimOrderAction]:
    """Generate uninformed two-sided passive and aggressive orders."""
    n = int(rng.poisson(max(0.0, expected_count)))
    actions: list[SimOrderAction] = []
    ref = max(10, int(round(ctx.mid)))
    for i in range(n):
        trader = f"noise_{(ctx.step + i) % 4}"
        side = Side.BUY if rng.random() < 0.5 else Side.SELL
        qty = int(rng.integers(1, 5))
        if rng.random() < 0.55:
            # Aggressive market/IOC order crossing touch.
            actions.append(
                SimOrderAction(
                    trader_id=trader,
                    kind="SUBMIT",
                    side=side,
                    qty=qty,
                    price=None,
                    order_type=OrderType.MARKET,
                    tag="noise_mkt",
                )
            )
        else:
            offset = int(rng.integers(1, 5))
            price = max(1, ref - offset) if side is Side.BUY else ref + offset
            actions.append(
                SimOrderAction(
                    trader_id=trader,
                    kind="SUBMIT",
                    side=side,
                    qty=qty,
                    price=price,
                    order_type=OrderType.LIMIT,
                    tag="noise_lmt",
                )
            )
    return actions


def generate_informed_actions(
    ctx: FlowContext,
    rng: np.random.Generator,
    expected_count: float,
) -> list[SimOrderAction]:
    """Generate informed adverse-selection orders trading on short-horizon fundamental edge."""
    n = int(rng.poisson(max(0.0, expected_count)))
    actions: list[SimOrderAction] = []
    if n == 0:
        return actions

    # Signal combines current fundamental discrepancy and short-horizon lookahead.
    fair_signal = 0.65 * ctx.future_fundamental + 0.35 * ctx.fundamental
    for i in range(n):
        edge_buy = (fair_signal - ctx.best_ask) if ctx.best_ask is not None else 0.0
        edge_sell = (ctx.best_bid - fair_signal) if ctx.best_bid is not None else 0.0
        side: Side | None = None
        limit_price: int | None = None
        if edge_buy > 1.2 and edge_buy >= edge_sell:
            side = Side.BUY
            limit_price = int(np.floor(fair_signal))
        elif edge_sell > 1.2:
            side = Side.SELL
            limit_price = max(1, int(np.ceil(fair_signal)))

        if side is None:
            continue

        qty = int(rng.integers(2, 7))
        actions.append(
            SimOrderAction(
                trader_id=f"informed_{i % 2}",
                kind="SUBMIT",
                side=side,
                qty=qty,
                price=limit_price,
                order_type=OrderType.IOC,
                tag="informed",
            )
        )
    return actions


def generate_momentum_actions(
    ctx: FlowContext,
    rng: np.random.Generator,
    expected_count: float,
) -> list[SimOrderAction]:
    """Generate trend-chasing flow proportional to recent mid-price momentum."""
    if abs(ctx.recent_return) < 1.25:
        return []
    intensity = expected_count * min(3.0, abs(ctx.recent_return) / 2.0)
    n = int(rng.poisson(max(0.0, intensity)))
    side = Side.BUY if ctx.recent_return > 0 else Side.SELL
    actions: list[SimOrderAction] = []
    for i in range(n):
        qty = int(rng.integers(1, 5))
        actions.append(
            SimOrderAction(
                trader_id=f"momentum_{i % 2}",
                kind="SUBMIT",
                side=side,
                qty=qty,
                price=None,
                order_type=OrderType.MARKET,
                tag="momentum",
            )
        )
    return actions


def generate_spoof_actions(
    ctx: FlowContext,
    rng: np.random.Generator,
    expected_count: float,
) -> list[SimOrderAction]:
    """Generate layering/spoofing orders placed away from touch to skew perceived depth."""
    n = int(rng.poisson(max(0.0, expected_count)))
    actions: list[SimOrderAction] = []
    ref = max(10, int(round(ctx.mid)))
    for i in range(n):
        side = Side.BUY if rng.random() < 0.5 else Side.SELL
        # Layer 2-4 ticks behind touch so it rarely fills before rapid cancellation.
        dist = int(rng.integers(2, 5))
        if side is Side.BUY:
            anchor = ctx.best_bid if ctx.best_bid is not None else ref - 2
            price = max(1, anchor - dist)
        else:
            anchor = ctx.best_ask if ctx.best_ask is not None else ref + 2
            price = anchor + dist
        qty = int(rng.integers(12, 30))
        actions.append(
            SimOrderAction(
                trader_id=f"spoofer_{i % 2}",
                kind="SUBMIT",
                side=side,
                qty=qty,
                price=price,
                order_type=OrderType.POST_ONLY,
                tag="spoof",
            )
        )
    return actions
