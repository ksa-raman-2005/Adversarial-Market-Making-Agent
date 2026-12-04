"""Common interfaces and data models for market-making strategies."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from mm.core.types import BookSnapshot, Fill


@dataclass(frozen=True, slots=True)
class MarketObservation:
    """Strictly causal market + account observation passed to strategies at step t."""

    step: int
    snapshot: BookSnapshot
    recent_market_fills: tuple[Fill, ...]
    own_fills: tuple[Fill, ...]
    position: int
    cash: float
    equity: float
    halted: bool = False


@dataclass(frozen=True, slots=True)
class QuoteProposal:
    """Raw unvalidated two-sided quote proposal emitted by a strategy."""

    bid_price: float | None
    bid_qty: float
    ask_price: float | None
    ask_qty: float
    post_only: bool = True
    reason: str = "normal"


class BaseMarketMaker(ABC):
    """Abstract base class for market-making strategies."""

    @abstractmethod
    def reset(self) -> None:
        """Reset all internal online state for a fresh episode."""

    @abstractmethod
    def on_step(self, obs: MarketObservation) -> QuoteProposal:
        """Produce a raw QuoteProposal from the current causal observation."""
