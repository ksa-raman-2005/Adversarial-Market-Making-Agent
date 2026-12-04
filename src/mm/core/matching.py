"""Deterministic price-time matching engine with explicit Self-Trade Prevention."""
from __future__ import annotations

from mm.core.book import OrderBook
from mm.core.types import (
    BookSnapshot,
    Fill,
    Order,
    OrderResult,
    OrderStatus,
    OrderType,
    Side,
    STPPolicy,
)


class MatchingEngine:
    """Pure deterministic price-time matching engine over an integer-tick OrderBook.

    Self-Trade Prevention (STP) policy defaults to ``STPPolicy.CANCEL_NEWEST``:
    when an incoming order would match a resting order belonging to the same
    ``trader_id``, matching halts immediately and the remaining incoming order is
    canceled, preserving the resting quote's queue position and preventing any
    self-trade fill. ``CANCEL_RESTING`` and ``CANCEL_BOTH`` are also supported.
    """

    def __init__(
        self,
        stp_policy: STPPolicy = STPPolicy.CANCEL_NEWEST,
        book: OrderBook | None = None,
    ) -> None:
        self.stp_policy = stp_policy
        self.book = book if book is not None else OrderBook()
        self._next_order_id = 1
        self._next_fill_id = 1
        self._next_seq = 1
        self._closed_order_ids: set[int] = set()
        self._emitted_fill_ids: set[int] = set()

    def submit_order(
        self,
        trader_id: str,
        side: Side,
        qty: int,
        price: int | None = None,
        order_type: OrderType = OrderType.LIMIT,
        timestamp: int = 0,
        order_id: int | None = None,
    ) -> OrderResult:
        """Validate, match, and optionally rest an order on the book."""
        assigned_id, reject_reason = self._validate_submission(
            qty=qty,
            price=price,
            order_type=order_type,
            order_id=order_id,
        )
        if reject_reason is not None:
            return OrderResult(
                order_id=assigned_id,
                status=OrderStatus.REJECTED,
                fills=(),
                filled_qty=0,
                remaining_qty=max(0, qty),
                rested=False,
                reject_reason=reject_reason,
            )

        if order_type is OrderType.POST_ONLY and self._would_cross(side=side, price=price):
            self._closed_order_ids.add(assigned_id)
            return OrderResult(
                order_id=assigned_id,
                status=OrderStatus.REJECTED,
                fills=(),
                filled_qty=0,
                remaining_qty=qty,
                rested=False,
                reject_reason="POST_ONLY_WOULD_CROSS",
            )

        seq = self._next_seq
        self._next_seq += 1
        incoming = Order(
            order_id=assigned_id,
            trader_id=trader_id,
            side=side,
            qty=qty,
            remaining_qty=qty,
            price=price,
            order_type=order_type,
            seq=seq,
            timestamp=timestamp,
        )

        fills: list[Fill] = []
        canceled_resting_ids: list[int] = []
        stp_triggered = False
        cancel_incoming_by_stp = False

        while incoming.remaining_qty > 0:
            resting = self.book.best_opposite_order(incoming.side)
            if resting is None:
                break
            assert resting.price is not None
            if not self._prices_cross(incoming.side, incoming.price, resting.price):
                break

            if resting.trader_id == incoming.trader_id:
                stp_triggered = True
                if self.stp_policy is STPPolicy.CANCEL_NEWEST:
                    cancel_incoming_by_stp = True
                    break
                if self.stp_policy is STPPolicy.CANCEL_RESTING:
                    removed = self.book.pop_best_opposite(incoming.side)
                    self._closed_order_ids.add(removed.order_id)
                    canceled_resting_ids.append(removed.order_id)
                    continue
                if self.stp_policy is STPPolicy.CANCEL_BOTH:
                    removed = self.book.pop_best_opposite(incoming.side)
                    self._closed_order_ids.add(removed.order_id)
                    canceled_resting_ids.append(removed.order_id)
                    cancel_incoming_by_stp = True
                    break

            fill_qty = min(incoming.remaining_qty, resting.remaining_qty)
            fill_id = self._next_fill_id
            self._next_fill_id += 1
            assert fill_id not in self._emitted_fill_ids
            self._emitted_fill_ids.add(fill_id)

            fill_seq = self._next_seq
            self._next_seq += 1
            fill = Fill(
                fill_id=fill_id,
                seq=fill_seq,
                timestamp=timestamp,
                price=resting.price,
                qty=fill_qty,
                maker_order_id=resting.order_id,
                taker_order_id=incoming.order_id,
                maker_trader_id=resting.trader_id,
                taker_trader_id=incoming.trader_id,
                taker_side=incoming.side,
            )
            fills.append(fill)

            incoming.remaining_qty -= fill_qty
            resting.remaining_qty -= fill_qty
            if resting.remaining_qty == 0:
                popped = self.book.pop_best_opposite(incoming.side)
                self._closed_order_ids.add(popped.order_id)

        rested = False
        if incoming.remaining_qty == 0:
            self._closed_order_ids.add(incoming.order_id)
            status = OrderStatus.FILLED
        elif (
            not cancel_incoming_by_stp
            and incoming.order_type in (OrderType.LIMIT, OrderType.POST_ONLY)
        ):
            self.book.add_resting(incoming)
            rested = True
            status = OrderStatus.PARTIAL if fills else OrderStatus.NEW
        else:
            self._closed_order_ids.add(incoming.order_id)
            status = OrderStatus.CANCELED

        return OrderResult(
            order_id=incoming.order_id,
            status=status,
            fills=tuple(fills),
            filled_qty=incoming.filled_qty,
            remaining_qty=incoming.remaining_qty,
            rested=rested,
            stp_triggered=stp_triggered,
            canceled_resting_ids=tuple(canceled_resting_ids),
        )

    def cancel_order(self, order_id: int, trader_id: str | None = None) -> Order | None:
        """Cancel an open order by ID. Safe no-op (returns None) for unknown IDs."""
        removed = self.book.remove_order(order_id, trader_id=trader_id)
        if removed is not None:
            self._closed_order_ids.add(removed.order_id)
        return removed

    def cancel_all(self, trader_id: str) -> list[Order]:
        """Cancel all open orders belonging to trader_id."""
        removed = self.book.cancel_all(trader_id)
        for order in removed:
            self._closed_order_ids.add(order.order_id)
        return removed

    def snapshot(self, depth: int = 5, timestamp: int = 0) -> BookSnapshot:
        """Return an L2 snapshot of the current order book."""
        return self.book.snapshot(depth=depth, timestamp=timestamp)

    def _validate_submission(
        self,
        qty: int,
        price: int | None,
        order_type: OrderType,
        order_id: int | None,
    ) -> tuple[int, str | None]:
        if order_id is None:
            assigned_id = self._next_order_id
            self._next_order_id += 1
        else:
            if order_id <= 0:
                return order_id, "INVALID_ORDER_ID"
            if (
                self.book.get_order(order_id) is not None
                or order_id in self._closed_order_ids
            ):
                return order_id, "DUPLICATE_ORDER_ID"
            assigned_id = order_id
            if order_id >= self._next_order_id:
                self._next_order_id = order_id + 1

        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            return assigned_id, "NON_POSITIVE_QTY"

        if order_type is OrderType.MARKET:
            if price is not None and (
                not isinstance(price, int) or isinstance(price, bool) or price <= 0
            ):
                return assigned_id, "INVALID_PRICE"
        else:
            if (
                price is None
                or not isinstance(price, int)
                or isinstance(price, bool)
                or price <= 0
            ):
                return assigned_id, "INVALID_LIMIT_PRICE"

        return assigned_id, None

    def _would_cross(self, side: Side, price: int | None) -> bool:
        if price is None:
            return False
        if side is Side.BUY:
            best_ask = self.book.best_ask()
            return best_ask is not None and price >= best_ask
        best_bid = self.book.best_bid()
        return best_bid is not None and price <= best_bid

    @staticmethod
    def _prices_cross(incoming_side: Side, incoming_price: int | None, resting_price: int) -> bool:
        if incoming_price is None:
            return True
        if incoming_side is Side.BUY:
            return incoming_price >= resting_price
        return incoming_price <= resting_price
