"""Unit tests for AccountLedger and LedgerManager exact accounting and invariants."""
from __future__ import annotations

import pytest

from mm.core import (
    DuplicateFillError,
    Fill,
    LedgerManager,
    SelfTradeError,
    Side,
)


def test_fifo_pnl_across_partial_close_and_flip() -> None:
    mgr = LedgerManager(maker_fee_bps=0, taker_fee_bps=0)
    fills = [
        Fill(1, 1, 1, price=100, qty=2, maker_order_id=1, taker_order_id=2,
             maker_trader_id="mm", taker_trader_id="t1", taker_side=Side.SELL),
        Fill(2, 2, 2, price=102, qty=1, maker_order_id=3, taker_order_id=4,
             maker_trader_id="mm", taker_trader_id="t2", taker_side=Side.SELL),
        # mm sells 4 @ 105: closes 2@100 (+10), closes 1@102 (+3), opens short 1@105
        Fill(3, 3, 3, price=105, qty=4, maker_order_id=5, taker_order_id=6,
             maker_trader_id="t3", taker_trader_id="mm", taker_side=Side.SELL),
    ]
    mgr.apply_fills(fills)
    mm = mgr.accounts["mm"]
    assert mm.position == -1
    assert mm.realized_pnl == 13.0
    assert mm.unrealized_pnl(mark_price=103.0) == 2.0
    assert mm.total_pnl(mark_price=103.0) == 15.0
    mgr.verify_conservation(mark_price=103.0)


def test_fees_rebates_and_conservation() -> None:
    # Maker gets -2 bps rebate, taker pays +5 bps fee.
    mgr = LedgerManager(maker_fee_bps=-2, taker_fee_bps=5)
    fill = Fill(
        fill_id=1,
        seq=1,
        timestamp=1,
        price=100,
        qty=10,
        maker_order_id=1,
        taker_order_id=2,
        maker_trader_id="mm",
        taker_trader_id="taker",
        taker_side=Side.BUY,
    )
    mgr.apply_fill(fill)
    # Notional = 1000. Maker rebate = -0.2, Taker fee = +0.5, Net exchange = +0.3.
    assert mgr.accounts["mm"].fees_paid == -0.2
    assert mgr.accounts["taker"].fees_paid == 0.5
    assert mgr.accounts["mm"].position == -10
    assert mgr.accounts["taker"].position == 10
    mgr.verify_conservation(mark_price=101)


def test_duplicate_fill_and_self_trade_rejected() -> None:
    mgr = LedgerManager()
    fill = Fill(
        fill_id=42,
        seq=1,
        timestamp=1,
        price=100,
        qty=1,
        maker_order_id=1,
        taker_order_id=2,
        maker_trader_id="a",
        taker_trader_id="b",
        taker_side=Side.BUY,
    )
    mgr.apply_fill(fill)
    with pytest.raises(DuplicateFillError):
        mgr.apply_fill(fill)

    self_fill = Fill(
        fill_id=43,
        seq=2,
        timestamp=2,
        price=100,
        qty=1,
        maker_order_id=3,
        taker_order_id=4,
        maker_trader_id="a",
        taker_trader_id="a",
        taker_side=Side.BUY,
    )
    with pytest.raises(SelfTradeError):
        mgr.apply_fill(self_fill)
