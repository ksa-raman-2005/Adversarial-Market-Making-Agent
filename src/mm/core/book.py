"""Pure deterministic integer-tick, integer-lot Limit Order Book."""
from __future__ import annotations

from bisect import bisect_left, insort
from collections import deque

from mm.core.types import BookSnapshot, Order, Side


class OrderBookError(ValueError):
    """Raised when an order book invariant is violated."""


class OrderBook:
    """Price-time priority limit order book using integer ticks and integer lots."""

    def __init__(self) -> None:
        self._bid_prices: list[int] = []  # sorted ascending; best bid is [-1]
        self._ask_prices: list[int] = []  # sorted ascending; best ask is [0]
        self._bids: dict[int, deque[Order]] = {}
        self._asks: dict[int, deque[Order]] = {}
        self._orders_by_id: dict[int, Order] = {}
        self._trader_orders: dict[str, set[int]] = {}

    def best_bid(self) -> int | None:
        """Highest bid price in ticks, or None if bid side is empty."""
        return self._bid_prices[-1] if self._bid_prices else None

    def best_ask(self) -> int | None:
        """Lowest ask price in ticks, or None if ask side is empty."""
        return self._ask_prices[0] if self._ask_prices else None

    def best_opposite_order(self, incoming_side: Side) -> Order | None:
        """Return the head resting order on the side opposite to incoming_side."""
        if incoming_side is Side.BUY:
            ask = self.best_ask()
            return self._asks[ask][0] if ask is not None else None
        bid = self.best_bid()
        return self._bids[bid][0] if bid is not None else None

    def get_order(self, order_id: int) -> Order | None:
        """Return resting order by ID, or None if absent."""
        return self._orders_by_id.get(order_id)

    def get_trader_orders(self, trader_id: str) -> list[Order]:
        """Return all open resting orders for a trader."""
        ids = self._trader_orders.get(trader_id)
        if not ids:
            return []
        return [self._orders_by_id[oid] for oid in sorted(ids)]

    def depth_at(self, side: Side, price: int) -> int:
        """Total open lot quantity resting at (side, price)."""
        levels = self._bids if side is Side.BUY else self._asks
        queue = levels.get(price)
        if not queue:
            return 0
        return sum(o.remaining_qty for o in queue)

    def total_resting_orders(self) -> int:
        """Number of open resting orders on the book."""
        return len(self._orders_by_id)

    def add_resting(self, order: Order) -> None:
        """Insert a non-crossing resting limit order into the book."""
        if order.price is None or order.price <= 0:
            raise OrderBookError("Resting order must have positive integer price.")
        if order.remaining_qty <= 0:
            raise OrderBookError("Resting order must have positive remaining_qty.")
        if order.order_id in self._orders_by_id:
            raise OrderBookError(f"Duplicate open order_id: {order.order_id}")

        if order.side is Side.BUY:
            best_ask = self.best_ask()
            if best_ask is not None and order.price >= best_ask:
                raise OrderBookError(
                    f"Resting BUY {order.price} would cross best ask {best_ask}."
                )
            self._insert_into_side(self._bid_prices, self._bids, order)
        else:
            best_bid = self.best_bid()
            if best_bid is not None and order.price <= best_bid:
                raise OrderBookError(
                    f"Resting SELL {order.price} would cross best bid {best_bid}."
                )
            self._insert_into_side(self._ask_prices, self._asks, order)

        self._orders_by_id[order.order_id] = order
        self._trader_orders.setdefault(order.trader_id, set()).add(order.order_id)

    def remove_order(self, order_id: int, trader_id: str | None = None) -> Order | None:
        """Remove a resting order from the book. Returns None if not found or unauthorized."""
        order = self._orders_by_id.get(order_id)
        if order is None:
            return None
        if trader_id is not None and order.trader_id != trader_id:
            return None
        if order.price is None:
            raise OrderBookError(f"Resting order {order_id} missing price.")

        prices = self._bid_prices if order.side is Side.BUY else self._ask_prices
        levels = self._bids if order.side is Side.BUY else self._asks
        queue = levels[order.price]
        queue.remove(order)
        if not queue:
            del levels[order.price]
            idx = bisect_left(prices, order.price)
            if idx < len(prices) and prices[idx] == order.price:
                prices.pop(idx)

        del self._orders_by_id[order_id]
        trader_set = self._trader_orders.get(order.trader_id)
        if trader_set is not None:
            trader_set.discard(order_id)
            if not trader_set:
                del self._trader_orders[order.trader_id]
        return order

    def pop_best_opposite(self, incoming_side: Side) -> Order:
        """Pop and remove the head resting order on the opposite side."""
        head = self.best_opposite_order(incoming_side)
        if head is None:
            raise OrderBookError("Cannot pop from empty opposite side.")
        removed = self.remove_order(head.order_id)
        assert removed is not None
        return removed

    def cancel_all(self, trader_id: str) -> list[Order]:
        """Cancel and return all resting orders belonging to trader_id."""
        order_ids = sorted(self._trader_orders.get(trader_id, ()))
        canceled: list[Order] = []
        for oid in order_ids:
            removed = self.remove_order(oid, trader_id=trader_id)
            if removed is not None:
                canceled.append(removed)
        return canceled

    def snapshot(self, depth: int = 5, timestamp: int = 0) -> BookSnapshot:
        """Build an immutable top-N L2 snapshot of the book."""
        depth = max(0, depth)
        top_bids: list[tuple[int, int]] = []
        for price in reversed(self._bid_prices[-depth:] if depth > 0 else []):
            qty = sum(o.remaining_qty for o in self._bids[price])
            top_bids.append((price, qty))

        top_asks: list[tuple[int, int]] = []
        for price in self._ask_prices[:depth] if depth > 0 else []:
            qty = sum(o.remaining_qty for o in self._asks[price])
            top_asks.append((price, qty))

        best_bid = self.best_bid()
        best_ask = self.best_ask()
        bid_size = sum(o.remaining_qty for o in self._bids[best_bid]) if best_bid is not None else 0
        ask_size = sum(o.remaining_qty for o in self._asks[best_ask]) if best_ask is not None else 0

        return BookSnapshot(
            timestamp=timestamp,
            best_bid=best_bid,
            best_ask=best_ask,
            bid_size=bid_size,
            ask_size=ask_size,
            bids=tuple(top_bids),
            asks=tuple(top_asks),
        )

    def validate_invariants(self) -> None:
        """Verify structural and economic book invariants."""
        best_bid = self.best_bid()
        best_ask = self.best_ask()
        if best_bid is not None and best_ask is not None and best_bid >= best_ask:
            raise OrderBookError(f"Crossed book invariant violated: {best_bid} >= {best_ask}")

        seen_ids: set[int] = set()
        for side, prices, levels in (
            (Side.BUY, self._bid_prices, self._bids),
            (Side.SELL, self._ask_prices, self._asks),
        ):
            if prices != sorted(prices) or len(prices) != len(set(prices)):
                raise OrderBookError(f"Price index unsorted or duplicated for {side}")
            if set(prices) != set(levels.keys()):
                raise OrderBookError(f"Price index out of sync with levels for {side}")
            for price, queue in levels.items():
                if not queue:
                    raise OrderBookError(f"Empty price level {price} retained on {side}")
                prev_seq = -1
                for order in queue:
                    if order.side is not side or order.price != price:
                        raise OrderBookError(f"Order {order.order_id} placed in wrong level")
                    if order.remaining_qty <= 0:
                        raise OrderBookError(f"Non-positive remaining_qty on {order.order_id}")
                    if order.seq <= prev_seq:
                        raise OrderBookError(f"FIFO seq invariant violated at {side} {price}")
                    prev_seq = order.seq
                    seen_ids.add(order.order_id)

        if seen_ids != set(self._orders_by_id.keys()):
            raise OrderBookError("_orders_by_id out of sync with price levels")

        rebuilt_trader_orders: dict[str, set[int]] = {}
        for oid, order in self._orders_by_id.items():
            rebuilt_trader_orders.setdefault(order.trader_id, set()).add(oid)
        if rebuilt_trader_orders != self._trader_orders:
            raise OrderBookError("_trader_orders index out of sync")

    @staticmethod
    def _insert_into_side(
        prices: list[int],
        levels: dict[int, deque[Order]],
        order: Order,
    ) -> None:
        assert order.price is not None
        if order.price not in levels:
            levels[order.price] = deque()
            insort(prices, order.price)
        levels[order.price].append(order)
