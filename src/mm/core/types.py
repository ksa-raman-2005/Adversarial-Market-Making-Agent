"""Core domain types for the integer-tick, integer-lot limit order book and matching engine."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Side(str, Enum):
    """Order side."""

    BUY = "BUY"
    SELL = "SELL"

    @property
    def opposite(self) -> Side:
        """Return the opposing side."""
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(str, Enum):
    """Supported order types."""

    LIMIT = "LIMIT"
    MARKET = "MARKET"
    IOC = "IOC"
    POST_ONLY = "POST_ONLY"


class OrderStatus(str, Enum):
    """Terminal or resting status returned for a submitted order."""

    NEW = "NEW"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"


class STPPolicy(str, Enum):
    """Self-Trade Prevention (STP) policy when incoming and resting orders share trader_id.

    Default policy across the engine is ``CANCEL_NEWEST``:
    - ``CANCEL_NEWEST``: Halts matching upon encountering a self-order and cancels the
      remaining incoming (newest) order so queue priority of the resting quote is preserved.
    - ``CANCEL_RESTING``: Cancels the resting self-order from the book and continues
      matching the incoming order against subsequent liquidity.
    - ``CANCEL_BOTH``: Cancels the conflicting resting self-order and immediately cancels
      the remaining incoming order.
    """

    CANCEL_NEWEST = "CANCEL_NEWEST"
    CANCEL_RESTING = "CANCEL_RESTING"
    CANCEL_BOTH = "CANCEL_BOTH"


@dataclass(slots=True)
class Order:
    """An order expressed strictly in integer ticks (price) and integer lots (qty)."""

    order_id: int
    trader_id: str
    side: Side
    qty: int
    remaining_qty: int
    price: int | None
    order_type: OrderType = OrderType.LIMIT
    seq: int = 0
    timestamp: int = 0

    @property
    def filled_qty(self) -> int:
        """Total quantity filled so far."""
        return self.qty - self.remaining_qty


@dataclass(frozen=True, slots=True)
class Fill:
    """Immutable trade execution event between one maker and one taker."""

    fill_id: int
    seq: int
    timestamp: int
    price: int
    qty: int
    maker_order_id: int
    taker_order_id: int
    maker_trader_id: str
    taker_trader_id: str
    taker_side: Side

    @property
    def buyer_trader_id(self) -> str:
        """Trader ID of the buyer."""
        return self.taker_trader_id if self.taker_side is Side.BUY else self.maker_trader_id

    @property
    def seller_trader_id(self) -> str:
        """Trader ID of the seller."""
        return self.taker_trader_id if self.taker_side is Side.SELL else self.maker_trader_id


@dataclass(frozen=True, slots=True)
class OrderResult:
    """Outcome of submitting an order to the matching engine."""

    order_id: int
    status: OrderStatus
    fills: tuple[Fill, ...]
    filled_qty: int
    remaining_qty: int
    rested: bool
    stp_triggered: bool = False
    canceled_resting_ids: tuple[int, ...] = ()
    reject_reason: str | None = None


@dataclass(frozen=True, slots=True)
class BookSnapshot:
    """Immutable L2 order book snapshot in integer ticks and lots."""

    timestamp: int
    best_bid: int | None
    best_ask: int | None
    bid_size: int
    ask_size: int
    bids: tuple[tuple[int, int], ...]
    asks: tuple[tuple[int, int], ...]

    @property
    def mid_ticks(self) -> float | None:
        """Mid-price in ticks when both sides are present."""
        if self.best_bid is None or self.best_ask is None:
            return None
        return 0.5 * (self.best_bid + self.best_ask)

    @property
    def spread_ticks(self) -> int | None:
        """Bid-ask spread in integer ticks when both sides are present."""
        if self.best_bid is None or self.best_ask is None:
            return None
        return self.best_ask - self.best_bid
