"""Documented TournamentAdapter stub pending official coordinator protocol."""
from __future__ import annotations

from dataclasses import dataclass

from mm.adapter.interface import AdapterStepUpdate, ExchangeAdapter
from mm.risk.gate import ApprovedQuotes


@dataclass(frozen=True, slots=True)
class TournamentConfig:
    """Provisional connection settings for the live Yubi tournament venue.

    Every field is an explicit assumption documented in ``docs/PROTOCOL.md`` and will
    be updated verbatim once the coordinator issues the official protocol spec.
    """

    endpoint_url: str = ""
    trader_id: str = "mm"
    symbol: str = "YUBI-SIM"
    auth_token: str = ""
    tick_size: int = 1
    lot_size: int = 1
    request_timeout_s: float = 2.0


class TournamentAdapter(ExchangeAdapter):
    """Clean documented stub for the live tournament exchange adapter.

    Do not use in production until ``docs/PROTOCOL.md`` is populated with the
    official wire specification from the coordinator. All network methods raise
    ``NotImplementedError`` rather than inventing an unverified protocol.
    """

    def __init__(self, config: TournamentConfig | None = None) -> None:
        self.config = config if config is not None else TournamentConfig()
        self.trader_id = self.config.trader_id

    def reset(self) -> AdapterStepUpdate:
        raise NotImplementedError(
            "TournamentAdapter.reset is a stub: tournament protocol not received yet "
            "(see docs/PROTOCOL.md)."
        )

    def apply_quotes(self, quotes: ApprovedQuotes) -> AdapterStepUpdate:
        if not isinstance(quotes, ApprovedQuotes):
            raise TypeError(
                "TournamentAdapter.apply_quotes requires RiskGate-validated ApprovedQuotes."
            )
        raise NotImplementedError(
            "TournamentAdapter.apply_quotes is a stub: tournament protocol not received yet "
            "(see docs/PROTOCOL.md)."
        )

    def cancel_all(self) -> None:
        raise NotImplementedError(
            "TournamentAdapter.cancel_all is a stub: tournament protocol not received yet "
            "(see docs/PROTOCOL.md)."
        )

    def current_state(self) -> AdapterStepUpdate:
        raise NotImplementedError(
            "TournamentAdapter.current_state is a stub: tournament protocol not received yet "
            "(see docs/PROTOCOL.md)."
        )
