"""Unit and property tests for M3 strategy, toxicity defenses, and M3b RiskGate."""
from __future__ import annotations

import math

from hypothesis import given, settings
from hypothesis import strategies as st

from mm.core import BookSnapshot, Fill, Side
from mm.risk import RiskConfig, RiskGate
from mm.sim import MarketSimulator, Split, generate_scenario, make_mm_quote_actions
from mm.strategy import (
    AdversarialMM,
    MarketObservation,
    NaiveBaselineMM,
    QuoteProposal,
    StrategyConfig,
    ToxicityEstimator,
)


def _snap(
    best_bid: int | None = 9998,
    best_ask: int | None = 10002,
    bid_size: int = 5,
    ask_size: int = 5,
    step: int = 1,
) -> BookSnapshot:
    bids = ((best_bid, bid_size),) if best_bid is not None else ()
    asks = ((best_ask, ask_size),) if best_ask is not None else ()
    return BookSnapshot(
        timestamp=step,
        best_bid=best_bid,
        best_ask=best_ask,
        bid_size=bid_size if best_bid is not None else 0,
        ask_size=ask_size if best_ask is not None else 0,
        bids=bids,
        asks=asks,
    )


def test_toxicity_estimator_distinguishes_benign_and_toxic_flow() -> None:
    est = ToxicityEstimator(mm_trader_id="mm", markout_horizon=2, initial_bucket_vol=10.0)

    # Benign alternating flow with neutral markout.
    for t in range(1, 21):
        side = Side.BUY if t % 2 == 0 else Side.SELL
        fill = Fill(t, t, t, 10000, 3, 100 + t, 200 + t, "mm", "noise_0", side)
        metrics = est.update(t, 10000.0, (fill,), (fill,))
    assert metrics.toxicity_score < 0.35

    # Toxic one-sided sweep with adverse post-fill price jump against MM.
    for t in range(21, 50):
        mid = 10000.0 + (t - 20) * 2.5
        fill = Fill(t, t, t, int(mid) - 2, 5, 100 + t, 200 + t, "mm", "informed_0", Side.BUY)
        metrics = est.update(t, mid, (fill,), (fill,))
    assert metrics.vpin > 0.65
    assert metrics.ofi_norm > 0.50
    assert metrics.adverse_markout > 0.5
    assert metrics.toxicity_score > 0.60


def test_adversarial_mm_skew_adaptation_and_spoof_immunity() -> None:
    cfg = StrategyConfig(gamma_bounds=(0.02, 0.20), kappa_bounds=(0.25, 1.50))
    agent = AdversarialMM(cfg)

    # Spoofed L2 depth (huge bid_size=500, tiny ask_size=2) with zero trades must not skew mid.
    q_spoof = agent.on_step(
        MarketObservation(
            step=1,
            snapshot=_snap(9998, 10002, bid_size=500, ask_size=2, step=1),
            recent_market_fills=(),
            own_fills=(),
            position=0,
            cash=0.0,
            equity=0.0,
        )
    )
    assert q_spoof.bid_price is not None and q_spoof.ask_price is not None
    quote_mid = 0.5 * (q_spoof.bid_price + q_spoof.ask_price)
    assert abs(quote_mid - 10000.0) < 0.25

    # Long inventory lowers reservation price relative to zero inventory.
    agent_long = AdversarialMM(cfg)
    q_long = agent_long.on_step(
        MarketObservation(
            step=1,
            snapshot=_snap(9998, 10002, step=1),
            recent_market_fills=(),
            own_fills=(),
            position=15,
            cash=-150000.0,
            equity=0.0,
        )
    )
    assert q_long.bid_price is not None and q_long.ask_price is not None
    assert 0.5 * (q_long.bid_price + q_long.ask_price) < quote_mid

    # Parameter adaptation stays within declared bounds under heavy adverse flow.
    for t in range(2, 40):
        mid = 10000.0 + t * 2.0
        f = Fill(t, t, t, int(mid) - 2, 4, t, 1000 + t, "mm", "informed_0", Side.BUY)
        agent.on_step(
            MarketObservation(
                step=t,
                snapshot=_snap(int(mid) - 2, int(mid) + 2, step=t),
                recent_market_fills=(f,),
                own_fills=(f,),
                position=-4,
                cash=40000.0,
                equity=0.0,
            )
        )
        assert cfg.gamma_bounds[0] <= agent.gamma <= cfg.gamma_bounds[1]
        assert cfg.kappa_bounds[0] <= agent.kappa <= cfg.kappa_bounds[1]


def test_adversarial_mm_beats_naive_baseline_under_toxic_stress() -> None:
    cfg = generate_scenario(Split.VAL, index=2, steps=400, stress_profile="toxic_storm")

    def run_agent(strategy: AdversarialMM | NaiveBaselineMM) -> float:
        sim = MarketSimulator(cfg)
        gate = RiskGate(RiskConfig(max_inventory=25, max_drawdown=5_000.0))
        strategy.reset()
        gate.reset()
        last_fills = ()
        last_mm_fills = ()
        for _ in range(cfg.steps):
            snap = sim.current_snapshot()
            acct = sim.ledger.accounts["mm"]
            mark = sim.current_mark_price()
            obs = MarketObservation(
                step=sim.step_idx,
                snapshot=snap,
                recent_market_fills=last_fills,
                own_fills=last_mm_fills,
                position=acct.position,
                cash=acct.cash,
                equity=acct.total_pnl(mark),
                halted=sim.halted,
            )
            prop = strategy.on_step(obs)
            bid_exp, ask_exp = sim.pending_exposure("mm")
            app = gate.filter(
                prop,
                acct.position,
                obs.equity,
                snap,
                halted=sim.halted,
                open_bid_exposure=bid_exp,
                open_ask_exposure=ask_exp,
            )
            acts = make_mm_quote_actions(
                "mm", app.bid_price, app.bid_qty, app.ask_price, app.ask_qty
            )
            step_res = sim.step(acts)
            last_fills = step_res.fills
            last_mm_fills = step_res.mm_fills
            assert abs(sim.ledger.accounts["mm"].position) <= 25
        return sim.ledger.accounts["mm"].total_pnl(sim.current_mark_price())

    adv_pnl = run_agent(AdversarialMM())
    base_pnl = run_agent(NaiveBaselineMM(half_spread_ticks=2.0, quote_size=4))
    assert adv_pnl > base_pnl


def test_risk_gate_drawdown_kill_switch_and_halt() -> None:
    gate = RiskGate(RiskConfig(max_inventory=10, max_drawdown=100.0, tick_size=5, lot_size=2))
    gate.reset(initial_equity=0.0)

    # Peak rises to +50, then drops to -55 -> drawdown = 105 >= 100 -> kill switch latches.
    _ = gate.filter(
        QuoteProposal(9990.0, 4.0, 10010.0, 4.0), position=0, equity=50.0, snapshot=_snap()
    )
    assert not gate.kill_switch_active
    killed = gate.filter(
        QuoteProposal(9990.0, 4.0, 10010.0, 4.0), position=0, equity=-55.0, snapshot=_snap()
    )
    assert killed.kill_switch_active is True
    assert killed.bid_price is None and killed.ask_price is None
    assert killed.bid_qty == 0 and killed.ask_qty == 0

    # Remains latched even if equity recovers until reset().
    still_killed = gate.filter(
        QuoteProposal(9990.0, 4.0, 10010.0, 4.0), position=0, equity=200.0, snapshot=_snap()
    )
    assert still_killed.kill_switch_active is True

    gate.reset(initial_equity=200.0)
    halted_out = gate.filter(
        QuoteProposal(9990.0, 4.0, 10010.0, 4.0),
        position=0,
        equity=200.0,
        snapshot=_snap(),
        halted=True,
    )
    assert halted_out.bid_price is None and halted_out.ask_price is None


_price_strat = st.one_of(
    st.none(),
    st.floats(min_value=-50, max_value=20000, allow_nan=False, allow_infinity=False),
    st.just(float("nan")),
    st.just(float("inf")),
    st.just(float("-inf")),
)
_qty_strat = st.one_of(
    st.floats(min_value=-10, max_value=100, allow_nan=False, allow_infinity=False),
    st.just(float("nan")),
    st.just(float("inf")),
    st.just(float("-inf")),
)


@settings(max_examples=80, deadline=None)
@given(
    bid_p=_price_strat,
    ask_p=_price_strat,
    bid_q=_qty_strat,
    ask_q=_qty_strat,
    pos=st.integers(min_value=-30, max_value=30),
    best_bid=st.one_of(st.none(), st.integers(min_value=1, max_value=12000)),
    best_ask=st.one_of(st.none(), st.integers(min_value=1, max_value=12000)),
    post_only=st.booleans(),
    tick_size=st.sampled_from([1, 2, 5]),
    lot_size=st.sampled_from([1, 2]),
)
def test_risk_gate_invariants_property(
    bid_p: float | None,
    ask_p: float | None,
    bid_q: float,
    ask_q: float,
    pos: int,
    best_bid: int | None,
    best_ask: int | None,
    post_only: bool,
    tick_size: int,
    lot_size: int,
) -> None:
    """RiskGate guarantees valid ticks/lots, non-crossed quotes, and inventory bounds."""
    cfg = RiskConfig(
        max_inventory=20,
        max_drawdown=10_000.0,
        tick_size=tick_size,
        lot_size=lot_size,
        max_quote_size=10,
    )
    gate = RiskGate(cfg)
    snap = _snap(best_bid=best_bid, best_ask=best_ask)
    out = gate.filter(
        QuoteProposal(bid_p, bid_q, ask_p, ask_q, post_only=post_only),
        position=pos,
        equity=0.0,
        snapshot=snap,
        own_resting_bids=(9990,) if best_bid is not None else (),
        own_resting_asks=(10010,) if best_ask is not None else (),
    )

    if out.bid_price is not None:
        assert out.bid_price >= cfg.min_price_ticks
        assert out.bid_price % tick_size == 0
        assert out.bid_qty > 0 and out.bid_qty % lot_size == 0
        assert out.bid_qty <= cfg.max_quote_size
        if pos >= cfg.max_inventory:
            raise AssertionError("Bid must be suppressed when position >= max_inventory")
        assert pos + out.bid_qty <= cfg.max_inventory
        if post_only and best_ask is not None:
            assert out.bid_price < best_ask
    else:
        assert out.bid_qty == 0

    if out.ask_price is not None:
        assert out.ask_price >= cfg.min_price_ticks
        assert out.ask_price % tick_size == 0
        assert out.ask_qty > 0 and out.ask_qty % lot_size == 0
        assert out.ask_qty <= cfg.max_quote_size
        if pos <= -cfg.max_inventory:
            raise AssertionError("Ask must be suppressed when position <= -max_inventory")
        assert pos - out.ask_qty >= -cfg.max_inventory
        if post_only and best_bid is not None:
            assert out.ask_price > best_bid
    else:
        assert out.ask_qty == 0

    if out.bid_price is not None and out.ask_price is not None:
        assert out.bid_price < out.ask_price
        assert not (math.isnan(out.bid_price) or math.isnan(out.ask_price))
