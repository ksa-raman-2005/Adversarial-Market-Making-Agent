"""Hypothesis property-based tests proving M1 core invariants."""
from __future__ import annotations

from collections import defaultdict

from hypothesis import given, settings
from hypothesis import strategies as st

from mm.core import (
    LedgerManager,
    MatchingEngine,
    OrderType,
    Side,
    STPPolicy,
    derive_seed,
    make_rng,
)

Action = tuple[str, str, Side, int, int, OrderType, int]


@st.composite
def order_action_sequence(draw: st.DrawFn) -> list[Action]:
    """Generate a bounded sequence of order submissions and cancels across traders."""
    n_actions = draw(st.integers(min_value=10, max_value=60))
    traders = ["mm", "noise_1", "noise_2", "informed"]
    order_types = [OrderType.LIMIT, OrderType.IOC, OrderType.POST_ONLY, OrderType.MARKET]
    actions: list[Action] = []
    for step in range(n_actions):
        kind = draw(st.sampled_from(["submit", "submit", "submit", "cancel", "cancel_all"]))
        trader = draw(st.sampled_from(traders))
        side = draw(st.sampled_from([Side.BUY, Side.SELL]))
        price = draw(st.integers(min_value=95, max_value=105))
        qty = draw(st.integers(min_value=1, max_value=8))
        otype = draw(st.sampled_from(order_types))
        cancel_idx = draw(st.integers(min_value=0, max_value=max(0, step)))
        actions.append((kind, trader, side, price, qty, otype, cancel_idx))
    return actions


def _run_sequence(
    actions: list[Action],
    stp_policy: STPPolicy,
    maker_fee_bps: int = -1,
    taker_fee_bps: int = 3,
) -> tuple[list[tuple[int, int, int, str, str]], dict[str, tuple[int, int]], tuple]:
    engine = MatchingEngine(stp_policy=stp_policy)
    ledger = LedgerManager(maker_fee_bps=maker_fee_bps, taker_fee_bps=taker_fee_bps)

    submitted_orders: list[tuple[int, str, int]] = []
    seen_fill_ids: set[int] = set()
    filled_by_order: dict[int, int] = defaultdict(int)
    fill_trace: list[tuple[int, int, int, str, str]] = []

    for t, (kind, trader, side, price, qty, otype, cancel_idx) in enumerate(actions, start=1):
        if kind == "cancel":
            if submitted_orders:
                target_id, target_trader, _ = submitted_orders[cancel_idx % len(submitted_orders)]
                engine.cancel_order(target_id, trader_id=target_trader)
        elif kind == "cancel_all":
            engine.cancel_all(trader)
        else:
            p = None if otype is OrderType.MARKET else price
            res = engine.submit_order(
                trader_id=trader,
                side=side,
                qty=qty,
                price=p,
                order_type=otype,
                timestamp=t,
            )
            submitted_orders.append((res.order_id, trader, qty))
            if res.fills:
                for fill in res.fills:
                    assert fill.fill_id not in seen_fill_ids
                    seen_fill_ids.add(fill.fill_id)
                    assert fill.maker_trader_id != fill.taker_trader_id
                    filled_by_order[fill.maker_order_id] += fill.qty
                    filled_by_order[fill.taker_order_id] += fill.qty
                    fill_trace.append(
                        (
                            fill.fill_id,
                            fill.price,
                            fill.qty,
                            fill.maker_trader_id,
                            fill.taker_trader_id,
                        )
                    )
                ledger.apply_fills(res.fills)

        engine.book.validate_invariants()
        snap = engine.snapshot()
        mark = snap.mid_ticks if snap.mid_ticks is not None else 100.0
        ledger.verify_conservation(mark_price=mark)

    # Verify cumulative filled quantity never exceeds original order size (no double-fills).
    orig_qty_map = {oid: oqty for oid, _, oqty in submitted_orders}
    for oid, total_filled in filled_by_order.items():
        assert 0 < total_filled <= orig_qty_map[oid]

    final_accounts = {
        tid: (acct.cash_scaled, acct.position) for tid, acct in sorted(ledger.accounts.items())
    }
    final_snap = engine.snapshot(depth=10, timestamp=len(actions))
    return fill_trace, final_accounts, (final_snap.bids, final_snap.asks)


@settings(max_examples=50, deadline=None)
@given(
    actions=order_action_sequence(),
    stp_policy=st.sampled_from(
        [STPPolicy.CANCEL_NEWEST, STPPolicy.CANCEL_RESTING, STPPolicy.CANCEL_BOTH]
    ),
)
def test_matching_and_ledger_invariants_property(
    actions: list[Action], stp_policy: STPPolicy
) -> None:
    """Prove zero double-fills, no self-trade, non-crossed book, conservation, and replay."""
    run_a = _run_sequence(actions, stp_policy=stp_policy)
    run_b = _run_sequence(actions, stp_policy=stp_policy)
    assert run_a == run_b


@settings(max_examples=30, deadline=None)
@given(seed=st.integers(min_value=0, max_value=2**31 - 1))
def test_deterministic_seeded_rng_replay(seed: int) -> None:
    """Same seed produces identical derived seeds and identical RNG streams."""
    s1 = derive_seed(seed, "stream", 1)
    s2 = derive_seed(seed, "stream", 1)
    assert s1 == s2
    r1 = make_rng(s1).integers(0, 10_000, size=16).tolist()
    r2 = make_rng(s2).integers(0, 10_000, size=16).tolist()
    assert r1 == r2
