"""Tests for M2 adversarial market simulator, flows, latency, regimes, and seed splits."""
from __future__ import annotations

import pytest

from mm.core import OrderType, Side
from mm.sim import (
    SEED_RANGES,
    MarketSimulator,
    Regime,
    ScenarioConfig,
    SimOrderAction,
    Split,
    generate_scenario,
    make_mm_quote_actions,
    split_seed,
)


def test_disjoint_seed_ranges_enforced() -> None:
    # Seed ranges must be pairwise disjoint.
    ranges = list(SEED_RANGES.values())
    for i, (lo_a, hi_a) in enumerate(ranges):
        for j, (lo_b, hi_b) in enumerate(ranges):
            if i != j:
                assert hi_a < lo_b or hi_b < lo_a

    # Wrong split seed raises ValueError.
    with pytest.raises(ValueError):
        ScenarioConfig(name="bad", split=Split.TEST, seed=split_seed(Split.TRAIN, 0))

    s_train = generate_scenario(Split.TRAIN, index=0, steps=100)
    s_test = generate_scenario(Split.TEST, index=0, steps=100)
    s_stress = generate_scenario(Split.STRESS, index=0, steps=100)
    assert s_train.seed != s_test.seed != s_stress.seed


def test_simulator_deterministic_replay_and_conservation() -> None:
    cfg = generate_scenario(Split.VAL, index=3, steps=120)

    def run_once() -> tuple[list[float], list[tuple[int, int, int]], float, int]:
        sim = MarketSimulator(cfg)
        marks: list[float] = []
        fill_sig: list[tuple[int, int, int]] = []
        for _t in range(cfg.steps):
            snap = sim.current_snapshot(depth=1)
            mid = (
                int(round(snap.mid_ticks))
                if snap.mid_ticks is not None
                else cfg.initial_mid_ticks
            )
            actions = make_mm_quote_actions(
                "mm", bid_price=mid - 2, bid_qty=2, ask_price=mid + 2, ask_qty=2
            )
            res = sim.step(actions)
            marks.append(res.mark_price)
            for f in res.fills:
                fill_sig.append((f.fill_id, f.price, f.qty))
        acct = sim.ledger.accounts["mm"]
        return marks, fill_sig, acct.total_pnl(marks[-1]), acct.position

    assert run_once() == run_once()


def test_mm_latency_delay_and_halt_resume() -> None:
    cfg = ScenarioConfig(
        name="latency_check",
        split=Split.TRAIN,
        seed=split_seed(Split.TRAIN, 42),
        steps=20,
        mm_latency_steps=2,
        noise_rate=0.0,
        informed_rate=0.0,
        momentum_rate=0.0,
        spoof_rate=0.0,
    )
    sim = MarketSimulator(cfg)
    # Submit an MM order inside the background spread at step 1; latency=2 means delivery at step 3.
    snap0 = sim.current_snapshot()
    assert snap0.best_bid is not None and snap0.best_ask is not None
    mm_bid = snap0.best_bid + 1
    assert mm_bid < snap0.best_ask

    r1 = sim.step(
        [
            SimOrderAction(
                trader_id="mm",
                kind="SUBMIT",
                side=Side.BUY,
                qty=3,
                price=mm_bid,
                order_type=OrderType.POST_ONLY,
            )
        ]
    )
    assert len(r1.mm_results) == 0
    assert sim.engine.book.get_trader_orders("mm") == []

    r2 = sim.step([])
    assert len(r2.mm_results) == 0
    assert sim.engine.book.get_trader_orders("mm") == []

    r3 = sim.step([])
    assert len(r3.mm_results) == 1
    assert r3.mm_results[0].rested is True
    assert len(sim.engine.book.get_trader_orders("mm")) == 1

    # Halt suppresses execution cleanly; resume restores normal stepping.
    sim.set_halted(True)
    r4 = sim.step(make_mm_quote_actions("mm", mm_bid, 1, snap0.best_ask - 1, 1))
    assert r4.halted is True
    assert r4.fills == ()
    sim.set_halted(False)
    r5 = sim.step([])
    assert r5.halted is False


def test_adversarial_flows_spoof_informed_momentum_and_regimes() -> None:
    cfg = ScenarioConfig(
        name="all_flows",
        split=Split.STRESS,
        seed=split_seed(Split.STRESS, 7),
        steps=200,
        mm_latency_steps=1,
        sigma_ticks=1.5,
        jump_prob=0.08,
        jump_size_ticks=8.0,
        noise_rate=2.5,
        informed_rate=1.2,
        momentum_rate=1.0,
        spoof_rate=1.2,
        spoof_lifetime_steps=2,
        regime_switch_prob=0.10,
        initial_regime=Regime.NORMAL,
    )
    sim = MarketSimulator(cfg)
    seen_regimes: set[Regime] = set()
    traders_seen: set[str] = set()
    for _ in range(cfg.steps):
        snap = sim.current_snapshot()
        mid = int(round(snap.mid_ticks)) if snap.mid_ticks is not None else cfg.initial_mid_ticks
        res = sim.step(make_mm_quote_actions("mm", mid - 2, 3, mid + 2, 3))
        seen_regimes.add(res.regime)
        for f in res.fills:
            traders_seen.add(f.maker_trader_id)
            traders_seen.add(f.taker_trader_id)

    assert len(seen_regimes) >= 2
    assert any(t.startswith("noise_") for t in traders_seen)
    assert any(t.startswith("informed_") for t in traders_seen)
    assert any(t.startswith("momentum_") for t in traders_seen)
    # Spoof orders expire rapidly so spoofer resting count never grows unboundedly.
    spoofer_open = len(sim.engine.book.get_trader_orders("spoofer_0")) + len(
        sim.engine.book.get_trader_orders("spoofer_1")
    )
    assert spoofer_open <= 10
