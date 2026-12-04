"""M7 hardening tests: edge cases, fuzzing, halt/resume, and full-stack deterministic replay."""
from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from mm.adapter import LocalSimAdapter, run_episode
from mm.core import (
    BookSnapshot,
    Fill,
    MatchingEngine,
    OrderStatus,
    OrderType,
    Side,
)
from mm.evaluate import compute_episode_metrics
from mm.risk import RiskConfig, RiskGate
from mm.sim import Split, generate_scenario
from mm.strategy import AdversarialMM, MarketObservation, NaiveBaselineMM


def test_edge_cases_empty_one_sided_crossed_feed_and_cancels() -> None:
    gate = RiskGate(RiskConfig(max_inventory=10, max_drawdown=500.0, tick_size=5, lot_size=2))
    adv = AdversarialMM()
    base = NaiveBaselineMM()

    # 1. Empty book
    empty = BookSnapshot(1, None, None, 0, 0, (), ())
    for strat in (adv, base):
        strat.reset()
        gate.reset()
        prop = strat.on_step(MarketObservation(1, empty, (), (), position=0, cash=0.0, equity=0.0))
        app = gate.filter(prop, position=0, equity=0.0, snapshot=empty)
        if app.bid_price is not None and app.ask_price is not None:
            assert app.bid_price < app.ask_price
            assert app.bid_price % 5 == 0 and app.ask_price % 5 == 0

    # 2. One-sided bid-only and ask-only books
    bid_only = BookSnapshot(2, 10_000, None, 4, 0, ((10_000, 4),), ())
    ask_only = BookSnapshot(3, None, 10_010, 0, 4, (), ((10_010, 4),))
    for snap in (bid_only, ask_only):
        for strat in (adv, base):
            prop = strat.on_step(
                MarketObservation(2, snap, (), (), position=0, cash=0.0, equity=0.0)
            )
            app = gate.filter(prop, position=0, equity=0.0, snapshot=snap)
            if app.bid_price is not None and app.ask_price is not None:
                assert app.bid_price < app.ask_price

    # 3. Crossed and non-positive external feeds safely rejected by RiskGate for both agents
    bad_feeds = (
        BookSnapshot(4, 10_015, 10_000, 5, 5, ((10_015, 5),), ((10_000, 5),)),
        BookSnapshot(5, 10_000, 10_000, 5, 5, ((10_000, 5),), ((10_000, 5),)),
        BookSnapshot(6, 0, 10_000, 5, 5, ((0, 5),), ((10_000, 5),)),
        BookSnapshot(7, -5, 10_000, 5, 5, ((-5, 5),), ((10_000, 5),)),
        BookSnapshot(8, 10_000, 0, 5, 5, ((10_000, 5),), ((0, 5),)),
        BookSnapshot(9, None, -10, 0, 5, (), ((-10, 5),)),
    )
    for bad_snap in bad_feeds:
        for strat in (adv, base):
            strat.reset()
            gate.reset()
            prop = strat.on_step(
                MarketObservation(bad_snap.timestamp, bad_snap, (), (), 0, 0.0, 0.0)
            )
            app = gate.filter(prop, position=0, equity=0.0, snapshot=bad_snap)
            assert app.bid_price is None and app.bid_qty == 0
            assert app.ask_price is None and app.ask_qty == 0
            assert "invalid_or_crossed_feed" in app.clipped_reasons

    # 4. Near-zero valid price boundary: best_ask == 1 prevents valid post-only bid >= 1
    tiny_ask = BookSnapshot(10, None, 1, 0, 5, (), ((1, 5),))
    gate.reset()
    app_tiny = gate.filter(
        adv.on_step(MarketObservation(10, tiny_ask, (), (), 0, 0.0, 0.0)),
        position=0,
        equity=0.0,
        snapshot=tiny_ask,
    )
    assert app_tiny.bid_price is None and app_tiny.bid_qty == 0

    # 5. MatchingEngine bad types, zero sizes, unknown-ID, already-canceled & already-filled cancels
    eng = MatchingEngine()
    assert eng.cancel_order(-1) is None
    assert eng.cancel_order(123456) is None
    assert eng.submit_order("mm", Side.BUY, qty=0, price=100).status is OrderStatus.REJECTED
    assert eng.submit_order("mm", Side.BUY, qty=True, price=100).status is OrderStatus.REJECTED  # type: ignore[arg-type]
    assert eng.submit_order("mm", Side.BUY, qty=1, price=True).status is OrderStatus.REJECTED  # type: ignore[arg-type]

    r = eng.submit_order("mm", Side.BUY, qty=2, price=100, order_type=OrderType.LIMIT)
    assert eng.cancel_order(r.order_id) is not None
    assert eng.cancel_order(r.order_id) is None  # repeated cancel is safe no-op

    # Cancel of an already-filled order ID (and partially-filled then fully-filled) is a safe no-op
    rested = eng.submit_order("mm", Side.SELL, qty=4, price=105, order_type=OrderType.LIMIT)
    taker = eng.submit_order("taker", Side.BUY, qty=4, price=105, order_type=OrderType.IOC)
    assert taker.status is OrderStatus.FILLED
    assert eng.cancel_order(rested.order_id) is None
    assert eng.cancel_order(taker.order_id) is None
    eng.book.validate_invariants()


def test_halt_and_resume_mid_episode() -> None:
    cfg = generate_scenario(Split.VAL, index=9, steps=120)
    adapter = LocalSimAdapter(cfg)
    strat = NaiveBaselineMM(
        half_spread_ticks=2.0, quote_size=4, fallback_mid=float(cfg.initial_mid_ticks)
    )
    gate = RiskGate(RiskConfig(max_inventory=25, max_drawdown=5_000.0))

    state = adapter.reset()
    strat.reset()
    gate.reset(initial_equity=state.equity)

    pre_halt_fills = 0
    halt_fills = 0
    post_resume_fills = 0
    post_resume_quotes = 0
    resting_count_at_halt = 0

    for step_num in range(1, 121):
        if step_num == 30:
            resting_count_at_halt = len(adapter.sim.engine.book.get_trader_orders("mm"))
            adapter.sim.set_halted(True)
        elif step_num == 50:
            adapter.sim.set_halted(False)

        prop = strat.on_step(state.to_observation())
        app = gate.filter(
            prop,
            state.position,
            state.equity,
            state.snapshot,
            halted=state.halted,
            open_bid_exposure=state.open_bid_exposure,
            open_ask_exposure=state.open_ask_exposure,
        )
        if state.halted:
            assert app.bid_price is None and app.ask_price is None
            assert app.bid_qty == 0 and app.ask_qty == 0
        elif step_num > 50 and (app.bid_price is not None or app.ask_price is not None):
            post_resume_quotes += 1

        state = adapter.apply_quotes(app)
        if step_num < 30:
            pre_halt_fills += len(state.own_fills)
        elif 30 <= step_num < 50:
            halt_fills += len(state.own_fills)
            assert state.market_fills == ()
        else:
            post_resume_fills += len(state.own_fills)

    assert resting_count_at_halt >= 0
    assert pre_halt_fills > 0
    assert halt_fills == 0
    assert post_resume_quotes > 0
    assert post_resume_fills > 0


@settings(max_examples=40, deadline=None)
@given(
    best_bids=st.lists(st.one_of(st.none(), st.integers(-5, 20000)), min_size=5, max_size=25),
    best_asks=st.lists(st.one_of(st.none(), st.integers(-5, 20000)), min_size=5, max_size=25),
    positions=st.lists(st.integers(-30, 30), min_size=5, max_size=25),
    halted_flags=st.lists(st.booleans(), min_size=5, max_size=25),
)
def test_fuzz_strategy_plus_risk_gate_arbitrary_feeds(
    best_bids: list[int | None],
    best_asks: list[int | None],
    positions: list[int],
    halted_flags: list[bool],
) -> None:
    """Fuzz AdversarialMM + RiskGate with arbitrary/crossed/non-positive/empty feeds and halts."""
    n = min(len(best_bids), len(best_asks), len(positions), len(halted_flags))
    strat = AdversarialMM()
    cfg = RiskConfig(max_inventory=20, max_drawdown=2000.0, tick_size=2, lot_size=2)
    gate = RiskGate(cfg)
    strat.reset()
    gate.reset()

    for t in range(1, n + 1):
        bb = best_bids[t - 1]
        ba = best_asks[t - 1]
        pos = positions[t - 1]
        halted = halted_flags[t - 1]
        snap = BookSnapshot(
            timestamp=t,
            best_bid=bb,
            best_ask=ba,
            bid_size=3 if bb is not None else 0,
            ask_size=3 if ba is not None else 0,
            bids=((bb, 3),) if bb is not None else (),
            asks=((ba, 3),) if ba is not None else (),
        )
        fake_fill = (
            (Fill(t, t, t, max(1, bb or ba or 100), 2, 1, 2, "mm", "other", Side.BUY),)
            if t % 3 == 0 and not halted
            else ()
        )
        obs = MarketObservation(t, snap, fake_fill, fake_fill, pos, 0.0, 0.0, halted=halted)
        prop = strat.on_step(obs)
        app = gate.filter(prop, pos, 0.0, snap, halted=halted)
        invalid_feed = (
            (bb is not None and bb <= 0)
            or (ba is not None and ba <= 0)
            or (bb is not None and ba is not None and bb >= ba)
        )
        if halted or invalid_feed:
            assert app.bid_price is None and app.ask_price is None
        if app.bid_price is not None and app.ask_price is not None:
            assert app.bid_price < app.ask_price
        if app.bid_price is not None:
            assert app.bid_price % 2 == 0 and app.bid_qty % 2 == 0
            assert pos + app.bid_qty <= cfg.max_inventory
        if app.ask_price is not None:
            assert app.ask_price % 2 == 0 and app.ask_qty % 2 == 0
            assert pos - app.ask_qty >= -cfg.max_inventory


def test_full_stack_deterministic_replay_across_splits() -> None:
    """Exact equality across fills, book/account history, and every EpisodeMetrics field."""
    risk_cfg = RiskConfig(max_inventory=25, max_drawdown=3_000.0)
    for split, idx in ((Split.VAL, 0), (Split.TEST, 2), (Split.STRESS, 1)):
        cfg = generate_scenario(split, index=idx, steps=200)

        def run_once(scenario=cfg):
            adapter = LocalSimAdapter(scenario)
            strat = AdversarialMM()
            gate = RiskGate(risk_cfg)
            state = adapter.reset()
            strat.reset()
            gate.reset(initial_equity=state.equity)
            history = [state]
            quoted_lots = 0
            while not state.done:
                prop = strat.on_step(state.to_observation())
                app = gate.filter(
                    prop,
                    state.position,
                    state.equity,
                    state.snapshot,
                    halted=state.halted,
                    open_bid_exposure=state.open_bid_exposure,
                    open_ask_exposure=state.open_ask_exposure,
                )
                quoted_lots += app.bid_qty + app.ask_qty
                state = adapter.apply_quotes(app)
                history.append(state)
            metrics = compute_episode_metrics(
                cfg=scenario,
                agent_name="AdversarialMM",
                history=history,
                quoted_lots=quoted_lots,
                max_inventory_cap=risk_cfg.max_inventory,
            )
            return history, metrics

        h1, m1 = run_once()
        h2, m2 = run_once()
        assert m1 == m2
        assert [
            (
                s.step,
                s.position,
                s.cash,
                s.equity,
                s.mark_price,
                s.own_fills,
                s.market_fills,
            )
            for s in h1
        ] == [
            (
                s.step,
                s.position,
                s.cash,
                s.equity,
                s.mark_price,
                s.own_fills,
                s.market_fills,
            )
            for s in h2
        ]
        # Verify run_episode path matches as well.
        h_ep = run_episode(LocalSimAdapter(cfg), AdversarialMM(), RiskGate(risk_cfg))
        assert [(s.step, s.own_fills, s.equity) for s in h_ep] == [
            (s.step, s.own_fills, s.equity) for s in h1
        ]
