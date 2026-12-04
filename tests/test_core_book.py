"""Unit tests for OrderBook and MatchingEngine price-time priority, order types, and STP."""
from __future__ import annotations

from mm.core import (
    MatchingEngine,
    OrderBook,
    OrderStatus,
    OrderType,
    Side,
    STPPolicy,
)


def test_price_time_priority_and_partial_fills() -> None:
    eng = MatchingEngine()
    # Two sellers at price 101, third seller at better price 100.
    r1 = eng.submit_order("s1", Side.SELL, qty=5, price=101, timestamp=1)
    r2 = eng.submit_order("s2", Side.SELL, qty=5, price=101, timestamp=2)
    r3 = eng.submit_order("s3", Side.SELL, qty=3, price=100, timestamp=3)
    assert r1.rested and r2.rested and r3.rested

    # Aggressive buy of 10 @ 101 sweeps s3 (3 @ 100), s1 (5 @ 101), then 2 from s2 @ 101.
    buy = eng.submit_order("b1", Side.BUY, qty=10, price=101, timestamp=4)
    assert buy.status is OrderStatus.FILLED
    assert buy.filled_qty == 10
    assert buy.remaining_qty == 0
    assert not buy.rested
    assert [(f.maker_trader_id, f.price, f.qty) for f in buy.fills] == [
        ("s3", 100, 3),
        ("s1", 101, 5),
        ("s2", 101, 2),
    ]

    snap = eng.snapshot()
    assert snap.best_bid is None
    assert snap.best_ask == 101
    assert snap.ask_size == 3
    eng.book.validate_invariants()


def test_order_types_post_only_ioc_and_market() -> None:
    eng = MatchingEngine()
    eng.submit_order("s1", Side.SELL, qty=4, price=105)
    eng.submit_order("b1", Side.BUY, qty=4, price=100)

    # POST_ONLY crossing the ask must be rejected without touching resting liquidity.
    po_bad = eng.submit_order("b2", Side.BUY, qty=2, price=105, order_type=OrderType.POST_ONLY)
    assert po_bad.status is OrderStatus.REJECTED
    assert po_bad.reject_reason == "POST_ONLY_WOULD_CROSS"
    assert eng.book.depth_at(Side.SELL, 105) == 4

    # POST_ONLY inside the spread rests cleanly.
    po_good = eng.submit_order("b2", Side.BUY, qty=2, price=102, order_type=OrderType.POST_ONLY)
    assert po_good.status is OrderStatus.NEW
    assert po_good.rested
    assert eng.book.best_bid() == 102

    # IOC sweeps available 4 @ 105 and cancels remaining 6 without resting.
    ioc = eng.submit_order("b3", Side.BUY, qty=10, price=106, order_type=OrderType.IOC)
    assert ioc.status is OrderStatus.CANCELED
    assert ioc.filled_qty == 4
    assert ioc.remaining_qty == 6
    assert not ioc.rested
    assert eng.book.best_ask() is None

    # MARKET sell hits b2 (2 @ 102) then partial b1 (1 @ 100).
    mkt = eng.submit_order("s2", Side.SELL, qty=3, order_type=OrderType.MARKET)
    assert mkt.status is OrderStatus.FILLED
    assert [(f.price, f.qty) for f in mkt.fills] == [(102, 2), (100, 1)]
    assert eng.book.depth_at(Side.BUY, 100) == 3
    eng.book.validate_invariants()


def test_stp_cancel_newest_default() -> None:
    eng = MatchingEngine()  # default STPPolicy.CANCEL_NEWEST
    assert eng.stp_policy is STPPolicy.CANCEL_NEWEST
    eng.submit_order("other", Side.SELL, qty=2, price=100)
    own_rest = eng.submit_order("mm", Side.SELL, qty=5, price=101)

    # mm buys 10 @ 101: fills 2 against "other" @ 100, then hits own resting order @ 101 -> stops.
    res = eng.submit_order("mm", Side.BUY, qty=10, price=101)
    assert res.stp_triggered is True
    assert res.status is OrderStatus.CANCELED
    assert res.filled_qty == 2
    assert res.remaining_qty == 8
    assert not res.rested
    assert all(f.maker_trader_id != f.taker_trader_id for f in res.fills)
    # Resting mm order remains intact on the book!
    assert eng.book.get_order(own_rest.order_id) is not None
    assert eng.book.depth_at(Side.SELL, 101) == 5
    eng.book.validate_invariants()


def test_stp_cancel_resting() -> None:
    eng = MatchingEngine(stp_policy=STPPolicy.CANCEL_RESTING)
    own_rest = eng.submit_order("mm", Side.SELL, qty=5, price=100)
    other_rest = eng.submit_order("other", Side.SELL, qty=4, price=101)

    res = eng.submit_order("mm", Side.BUY, qty=6, price=101)
    assert res.stp_triggered is True
    assert res.canceled_resting_ids == (own_rest.order_id,)
    assert res.filled_qty == 4
    assert res.remaining_qty == 2
    assert res.rested is True
    assert res.status is OrderStatus.PARTIAL
    assert eng.book.get_order(own_rest.order_id) is None
    assert eng.book.get_order(other_rest.order_id) is None
    assert eng.book.best_bid() == 101
    eng.book.validate_invariants()


def test_stp_cancel_both() -> None:
    eng = MatchingEngine(stp_policy=STPPolicy.CANCEL_BOTH)
    own_rest = eng.submit_order("mm", Side.SELL, qty=5, price=100)
    eng.submit_order("other", Side.SELL, qty=4, price=101)

    res = eng.submit_order("mm", Side.BUY, qty=6, price=101)
    assert res.stp_triggered is True
    assert res.canceled_resting_ids == (own_rest.order_id,)
    assert res.filled_qty == 0
    assert res.remaining_qty == 6
    assert not res.rested
    assert res.status is OrderStatus.CANCELED
    assert eng.book.get_order(own_rest.order_id) is None
    assert eng.book.best_ask() == 101
    eng.book.validate_invariants()


def test_cancels_and_validation_edge_cases() -> None:
    eng = MatchingEngine()
    assert eng.cancel_order(9999) is None  # unknown ID is a safe no-op

    r1 = eng.submit_order("mm", Side.BUY, qty=5, price=100, order_id=10)
    assert r1.order_id == 10

    # Duplicate order ID rejected.
    dup = eng.submit_order("mm", Side.BUY, qty=1, price=99, order_id=10)
    assert dup.status is OrderStatus.REJECTED
    assert dup.reject_reason == "DUPLICATE_ORDER_ID"

    # Unauthorized cancel by another trader returns None.
    assert eng.cancel_order(10, trader_id="attacker") is None
    assert eng.book.get_order(10) is not None

    # Invalid qty / prices rejected.
    assert eng.submit_order("mm", Side.BUY, qty=0, price=100).status is OrderStatus.REJECTED
    assert eng.submit_order("mm", Side.BUY, qty=-3, price=100).status is OrderStatus.REJECTED
    assert eng.submit_order("mm", Side.BUY, qty=1, price=0).status is OrderStatus.REJECTED
    assert eng.submit_order("mm", Side.BUY, qty=1, price=None).status is OrderStatus.REJECTED

    # Empty and one-sided snapshots.
    snap_one_sided = eng.snapshot()
    assert snap_one_sided.best_bid == 100
    assert snap_one_sided.best_ask is None
    assert snap_one_sided.mid_ticks is None
    assert snap_one_sided.spread_ticks is None

    canceled = eng.cancel_all("mm")
    assert len(canceled) == 1
    assert OrderBook().snapshot().bids == ()
    eng.book.validate_invariants()
