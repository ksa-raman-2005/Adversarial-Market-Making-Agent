"""Exact cash, inventory, fee, and FIFO realized/unrealized PnL accounting ledger."""
from __future__ import annotations

from collections import deque

from mm.core.types import Fill, Side

# 1 tick-lot = 10,000 scaled units so integer basis-point fees are exact without floats.
FEE_SCALE = 10_000


class LedgerError(ValueError):
    """Base error for ledger invariant violations."""


class DuplicateFillError(LedgerError):
    """Raised if the same fill_id is applied more than once."""


class SelfTradeError(LedgerError):
    """Raised if maker_trader_id equals taker_trader_id."""


class LedgerInvariantError(LedgerError):
    """Raised when cash, position, or PnL conservation checks fail."""


class AccountLedger:
    """Single-trader inventory, cash, fee, and FIFO-lot PnL ledger."""

    def __init__(self, trader_id: str, initial_cash: int = 0) -> None:
        self.trader_id = trader_id
        self.initial_cash_scaled: int = initial_cash * FEE_SCALE
        self.cash_scaled: int = self.initial_cash_scaled
        self.position: int = 0
        self.realized_gross_scaled: int = 0
        self.fees_paid_scaled: int = 0
        self.volume_lots: int = 0
        self.num_fills: int = 0
        self._open_lots: deque[list[int]] = deque()  # [qty, entry_price_ticks]
        self._seen_fill_ids: set[int] = set()

    @property
    def cash(self) -> float:
        """Cash balance in tick-lot units."""
        return self.cash_scaled / FEE_SCALE

    @property
    def fees_paid(self) -> float:
        """Cumulative fees paid (negative means net rebates) in tick-lot units."""
        return self.fees_paid_scaled / FEE_SCALE

    @property
    def realized_pnl(self) -> float:
        """Net realized PnL (after fees) in tick-lot units."""
        return (self.realized_gross_scaled - self.fees_paid_scaled) / FEE_SCALE

    def unrealized_gross_scaled(self, mark_price: float) -> float:
        """Gross unrealized PnL in scaled units at the given mark price."""
        if self.position == 0:
            return 0.0
        if self.position > 0:
            return sum(lot[0] * (mark_price - lot[1]) * FEE_SCALE for lot in self._open_lots)
        return sum(lot[0] * (lot[1] - mark_price) * FEE_SCALE for lot in self._open_lots)

    def unrealized_pnl(self, mark_price: float) -> float:
        """Unrealized PnL in tick-lot units at the given mark price."""
        return self.unrealized_gross_scaled(mark_price) / FEE_SCALE

    def equity(self, mark_price: float) -> float:
        """Mark-to-market equity in tick-lot units."""
        return (self.cash_scaled + self.position * mark_price * FEE_SCALE) / FEE_SCALE

    def total_pnl(self, mark_price: float) -> float:
        """Total mark-to-market net PnL (realized + unrealized - fees) in tick-lot units."""
        return (
            self.cash_scaled
            + self.position * mark_price * FEE_SCALE
            - self.initial_cash_scaled
        ) / FEE_SCALE

    def apply_trade(
        self,
        fill_id: int,
        side: Side,
        price: int,
        qty: int,
        fee_bps: int = 0,
    ) -> None:
        """Apply a trade fill for this account, enforcing duplicate-fill rejection."""
        if fill_id in self._seen_fill_ids:
            raise DuplicateFillError(
                f"Duplicate fill_id {fill_id} for trader {self.trader_id}"
            )
        if qty <= 0 or price <= 0:
            raise LedgerError("Fill price and qty must be positive integers.")

        self._seen_fill_ids.add(fill_id)
        notional_scaled = price * qty * FEE_SCALE
        fee_scaled = price * qty * fee_bps  # exact in 1/10_000 units

        if side is Side.BUY:
            self.cash_scaled -= notional_scaled + fee_scaled
            self._update_fifo_lots(signed_qty=qty, price=price)
            self.position += qty
        else:
            self.cash_scaled += notional_scaled - fee_scaled
            self._update_fifo_lots(signed_qty=-qty, price=price)
            self.position -= qty

        self.fees_paid_scaled += fee_scaled
        self.volume_lots += qty
        self.num_fills += 1

    def verify_account_identity(self, mark_price: int | float) -> None:
        """Verify FIFO lot sum == position and realized + unrealized == net_pnl + fees."""
        lot_sum = sum(lot[0] for lot in self._open_lots)
        expected_lots = abs(self.position)
        if lot_sum != expected_lots:
            raise LedgerInvariantError(
                f"{self.trader_id}: open lot qty {lot_sum} != abs(position) {expected_lots}"
            )

        lhs = self.realized_gross_scaled + self.unrealized_gross_scaled(mark_price)
        rhs = (
            self.cash_scaled
            + self.position * mark_price * FEE_SCALE
            - self.initial_cash_scaled
            + self.fees_paid_scaled
        )
        tol = 0.0 if isinstance(mark_price, int) else max(1e-5, 1e-10 * max(abs(lhs), abs(rhs)))
        if abs(lhs - rhs) > tol:
            raise LedgerInvariantError(
                f"{self.trader_id}: PnL identity mismatch lhs={lhs} rhs={rhs}"
            )

    def _update_fifo_lots(self, signed_qty: int, price: int) -> None:
        qty = abs(signed_qty)
        if self.position == 0 or (self.position > 0 and signed_qty > 0) or (
            self.position < 0 and signed_qty < 0
        ):
            self._open_lots.append([qty, price])
            return

        closing_long = self.position > 0
        rem = qty
        while rem > 0 and self._open_lots:
            head = self._open_lots[0]
            close_qty = min(rem, head[0])
            entry_price = head[1]
            if closing_long:
                self.realized_gross_scaled += close_qty * (price - entry_price) * FEE_SCALE
            else:
                self.realized_gross_scaled += close_qty * (entry_price - price) * FEE_SCALE

            head[0] -= close_qty
            rem -= close_qty
            if head[0] == 0:
                self._open_lots.popleft()

        if rem > 0:
            self._open_lots.append([rem, price])


class LedgerManager:
    """Multi-trader settlement ledger enforcing zero double-fills and exact conservation."""

    def __init__(self, maker_fee_bps: int = 0, taker_fee_bps: int = 0) -> None:
        self.maker_fee_bps = maker_fee_bps
        self.taker_fee_bps = taker_fee_bps
        self.accounts: dict[str, AccountLedger] = {}
        self.exchange_fees_scaled: int = 0
        self._applied_fill_ids: set[int] = set()

    def get_or_create(self, trader_id: str, initial_cash: int = 0) -> AccountLedger:
        """Fetch an existing trader account or initialize one."""
        acct = self.accounts.get(trader_id)
        if acct is None:
            acct = AccountLedger(trader_id=trader_id, initial_cash=initial_cash)
            self.accounts[trader_id] = acct
        return acct

    def apply_fill(
        self,
        fill: Fill,
        maker_fee_bps: int | None = None,
        taker_fee_bps: int | None = None,
    ) -> None:
        """Settle a single Fill between maker and taker with strict invariant checks."""
        if fill.fill_id in self._applied_fill_ids:
            raise DuplicateFillError(f"Fill {fill.fill_id} already settled.")
        if fill.maker_trader_id == fill.taker_trader_id:
            raise SelfTradeError(
                f"Self-trade detected on fill {fill.fill_id} for {fill.maker_trader_id}"
            )

        self._applied_fill_ids.add(fill.fill_id)
        m_bps = self.maker_fee_bps if maker_fee_bps is None else maker_fee_bps
        t_bps = self.taker_fee_bps if taker_fee_bps is None else taker_fee_bps

        maker_side = fill.taker_side.opposite
        maker = self.get_or_create(fill.maker_trader_id)
        taker = self.get_or_create(fill.taker_trader_id)

        maker.apply_trade(
            fill_id=fill.fill_id,
            side=maker_side,
            price=fill.price,
            qty=fill.qty,
            fee_bps=m_bps,
        )
        taker.apply_trade(
            fill_id=fill.fill_id,
            side=fill.taker_side,
            price=fill.price,
            qty=fill.qty,
            fee_bps=t_bps,
        )
        self.exchange_fees_scaled += fill.price * fill.qty * (m_bps + t_bps)

    def apply_fills(self, fills: tuple[Fill, ...] | list[Fill]) -> None:
        """Settle an ordered sequence of Fill events."""
        for fill in fills:
            self.apply_fill(fill)

    def verify_conservation(self, mark_price: int | float = 100) -> None:
        """Verify global position=0, exact cash+fees conservation, and per-account PnL."""
        total_pos = sum(a.position for a in self.accounts.values())
        if total_pos != 0:
            raise LedgerInvariantError(f"Position conservation violated: sum={total_pos}")

        total_cash = sum(a.cash_scaled for a in self.accounts.values())
        total_init = sum(a.initial_cash_scaled for a in self.accounts.values())
        if total_cash + self.exchange_fees_scaled != total_init:
            raise LedgerInvariantError(
                "Cash conservation violated: "
                f"cash={total_cash} + fees={self.exchange_fees_scaled} != init={total_init}"
            )

        for acct in self.accounts.values():
            acct.verify_account_identity(mark_price=mark_price)
