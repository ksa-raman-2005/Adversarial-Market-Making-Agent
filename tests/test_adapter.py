"""Tests for M4 ExchangeAdapter, LocalSimAdapter, and TournamentAdapter stub."""
from __future__ import annotations

import pytest

from mm.adapter import (
    LocalSimAdapter,
    TournamentAdapter,
    TournamentConfig,
    run_episode,
)
from mm.risk import RiskConfig, RiskGate
from mm.sim import Split, generate_scenario
from mm.strategy import AdversarialMM, NaiveBaselineMM, QuoteProposal


def test_local_sim_adapter_episode_and_deterministic_replay() -> None:
    cfg = generate_scenario(Split.VAL, index=5, steps=150)

    def execute() -> list[tuple[int, int, float, float]]:
        adapter = LocalSimAdapter(cfg)
        strategy = AdversarialMM()
        gate = RiskGate(RiskConfig(max_inventory=25, max_drawdown=5_000.0))
        hist = run_episode(adapter, strategy, gate)
        assert len(hist) == cfg.steps + 1
        assert hist[-1].done is True
        return [(s.step, s.position, s.cash, s.equity) for s in hist]

    assert execute() == execute()


def test_local_sim_adapter_rejects_unvalidated_proposal() -> None:
    cfg = generate_scenario(Split.VAL, index=1, steps=20)
    adapter = LocalSimAdapter(cfg)
    raw = QuoteProposal(9998.0, 2.0, 10002.0, 2.0)
    with pytest.raises(TypeError):
        adapter.apply_quotes(raw)  # type: ignore[arg-type]


def test_local_sim_adapter_cancel_all() -> None:
    cfg = generate_scenario(Split.VAL, index=4, steps=30)
    adapter = LocalSimAdapter(cfg)
    hist = run_episode(adapter, NaiveBaselineMM(), RiskGate(), max_steps=10)
    assert len(hist) == 11
    adapter.cancel_all()
    assert adapter.sim.engine.book.get_trader_orders("mm") == []


def test_tournament_adapter_documented_stub() -> None:
    stub = TournamentAdapter(TournamentConfig(symbol="YUBI-TEST", trader_id="bot1"))
    assert stub.trader_id == "bot1"
    with pytest.raises(NotImplementedError, match="PROTOCOL.md"):
        stub.reset()
    with pytest.raises(NotImplementedError, match="PROTOCOL.md"):
        stub.cancel_all()
    with pytest.raises(NotImplementedError, match="PROTOCOL.md"):
        stub.current_state()
    with pytest.raises(TypeError):
        stub.apply_quotes(QuoteProposal(100.0, 1.0, 102.0, 1.0))  # type: ignore[arg-type]
