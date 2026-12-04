"""Abstract ExchangeAdapter interface and episode runner."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from mm.core.types import BookSnapshot, Fill
from mm.risk.gate import ApprovedQuotes, RiskGate
from mm.strategy.base import BaseMarketMaker, MarketObservation


@dataclass(frozen=True, slots=True)
class AdapterStepUpdate:
    """Normalized market and account state returned by an ExchangeAdapter."""

    step: int
    snapshot: BookSnapshot
    market_fills: tuple[Fill, ...]
    own_fills: tuple[Fill, ...]
    position: int
    cash: float
    equity: float
    mark_price: float
    halted: bool = False
    open_bid_exposure: int = 0
    open_ask_exposure: int = 0
    own_resting_bids: tuple[int, ...] = ()
    own_resting_asks: tuple[int, ...] = ()
    done: bool = False
    regime: str = "UNKNOWN"

    def to_observation(self) -> MarketObservation:
        """Convert adapter state into a strictly causal MarketObservation for strategies."""
        return MarketObservation(
            step=self.step,
            snapshot=self.snapshot,
            recent_market_fills=self.market_fills,
            own_fills=self.own_fills,
            position=self.position,
            cash=self.cash,
            equity=self.equity,
            halted=self.halted,
        )


class ExchangeAdapter(ABC):
    """Unified venue interface separating trading strategies from exchange transport."""

    trader_id: str

    @abstractmethod
    def reset(self) -> AdapterStepUpdate:
        """Initialize or reset the venue session and return initial market state."""

    @abstractmethod
    def apply_quotes(self, quotes: ApprovedQuotes) -> AdapterStepUpdate:
        """Submit RiskGate-approved quotes and advance to the next market state."""

    @abstractmethod
    def cancel_all(self) -> None:
        """Cancel all open resting orders for this trader."""

    @abstractmethod
    def current_state(self) -> AdapterStepUpdate:
        """Return the latest synchronized market and account state."""


def run_episode(
    adapter: ExchangeAdapter,
    strategy: BaseMarketMaker,
    risk_gate: RiskGate,
    max_steps: int | None = None,
) -> list[AdapterStepUpdate]:
    """Execute a complete Adapter -> Strategy -> RiskGate -> Adapter episode loop."""
    state = adapter.reset()
    strategy.reset()
    risk_gate.reset(initial_equity=state.equity)

    history: list[AdapterStepUpdate] = [state]
    steps_run = 0
    while not state.done and (max_steps is None or steps_run < max_steps):
        obs = state.to_observation()
        proposal = strategy.on_step(obs)
        approved = risk_gate.filter(
            proposal=proposal,
            position=state.position,
            equity=state.equity,
            snapshot=state.snapshot,
            halted=state.halted,
            own_resting_bids=state.own_resting_bids,
            own_resting_asks=state.own_resting_asks,
            open_bid_exposure=state.open_bid_exposure,
            open_ask_exposure=state.open_ask_exposure,
        )
        state = adapter.apply_quotes(approved)
        history.append(state)
        steps_run += 1
    return history
