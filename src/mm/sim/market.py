"""Deterministic adversarial market simulator integrating MatchingEngine and Ledger."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from mm.core.ledger import LedgerManager
from mm.core.matching import MatchingEngine
from mm.core.rng import derive_seed, make_rng
from mm.core.types import BookSnapshot, Fill, OrderResult, OrderType, Side, STPPolicy
from mm.sim.flows import (
    FlowContext,
    SimOrderAction,
    generate_background_lp_actions,
    generate_informed_actions,
    generate_momentum_actions,
    generate_noise_actions,
    generate_spoof_actions,
)
from mm.sim.scenarios import DEFAULT_REGIME_PARAMS, Regime, ScenarioConfig


@dataclass(frozen=True, slots=True)
class MarketStepResult:
    """Telemetry emitted at the conclusion of each simulation step."""

    step: int
    regime: Regime
    fundamental: float
    snapshot: BookSnapshot
    mark_price: float
    fills: tuple[Fill, ...]
    mm_fills: tuple[Fill, ...]
    mm_results: tuple[OrderResult, ...]
    halted: bool = False


class MarketSimulator:
    """Seeded multi-agent market simulator with latency, regimes, and toxic flow."""

    def __init__(
        self,
        config: ScenarioConfig,
        mm_trader_id: str = "mm",
        stp_policy: STPPolicy = STPPolicy.CANCEL_NEWEST,
    ) -> None:
        self.config = config
        self.mm_trader_id = mm_trader_id
        self.engine = MatchingEngine(stp_policy=stp_policy)
        self.ledger = LedgerManager(
            maker_fee_bps=config.maker_fee_bps,
            taker_fee_bps=config.taker_fee_bps,
        )
        self.ledger.get_or_create(mm_trader_id, initial_cash=0)

        self._regime_rng = make_rng(derive_seed(config.seed, "regime"))
        self._flow_rng = make_rng(derive_seed(config.seed, "flows"))
        self._bg_rng = make_rng(derive_seed(config.seed, "bg_lp"))

        # Pre-generate latent fundamental path so informed flow gets short-horizon signal.
        self._fundamental_path, self._regime_path = self._build_latent_paths()
        self.step_idx: int = 0
        self.halted: bool = False
        self._mid_history: deque[float] = deque([float(config.initial_mid_ticks)], maxlen=8)
        self._pending_mm_actions: deque[tuple[int, list[SimOrderAction]]] = deque()
        self._active_spoofs: list[tuple[int, int]] = []  # (expire_step, order_id)
        self._all_fills: list[Fill] = []

        # Seed initial background liquidity so step 0 starts with a two-sided book.
        init_ctx = FlowContext(
            step=0,
            fundamental=float(config.initial_mid_ticks),
            future_fundamental=float(
                self._fundamental_path[min(2, len(self._fundamental_path) - 1)]
            ),
            best_bid=None,
            best_ask=None,
            mid=float(config.initial_mid_ticks),
            recent_return=0.0,
        )
        for act in generate_background_lp_actions(init_ctx, self._bg_rng):
            self._execute_action(act, timestamp=0)

    def current_snapshot(self, depth: int = 5) -> BookSnapshot:
        """Return current L2 book snapshot."""
        return self.engine.snapshot(depth=depth, timestamp=self.step_idx)

    def current_mark_price(self) -> float:
        """Best available mark price (book mid if two-sided, else last fundamental)."""
        snap = self.engine.snapshot(depth=1, timestamp=self.step_idx)
        if snap.mid_ticks is not None:
            return snap.mid_ticks
        idx = min(self.step_idx, len(self._fundamental_path) - 1)
        return float(self._fundamental_path[idx])

    def pending_exposure(self, trader_id: str | None = None) -> tuple[int, int]:
        """Return worst-case (bid_qty, ask_qty) across resting and in-flight orders."""
        tid = trader_id or self.mm_trader_id
        bid_exp = 0
        ask_exp = 0
        for order in self.engine.book.get_trader_orders(tid):
            if order.side is Side.BUY:
                bid_exp += order.remaining_qty
            else:
                ask_exp += order.remaining_qty
        for _, acts in self._pending_mm_actions:
            for act in acts:
                if act.trader_id == tid and act.kind == "SUBMIT":
                    if act.side is Side.BUY:
                        bid_exp += act.qty
                    elif act.side is Side.SELL:
                        ask_exp += act.qty
        return bid_exp, ask_exp

    def set_halted(self, halted: bool) -> None:
        """Toggle trading halt state (used for halt/resume resilience tests)."""
        self.halted = halted

    def step(self, mm_actions: list[SimOrderAction] | None = None) -> MarketStepResult:
        """Advance the simulation by 1 step, enforcing MM latency and full invariants."""
        self.step_idx += 1
        t = self.step_idx
        regime = self._regime_path[min(t, len(self._regime_path) - 1)]
        fundamental = float(self._fundamental_path[min(t, len(self._fundamental_path) - 1)])
        future_fundamental = float(
            self._fundamental_path[min(t + 2, len(self._fundamental_path) - 1)]
        )
        rparams = DEFAULT_REGIME_PARAMS[regime]

        step_fills: list[Fill] = []
        mm_results: list[OrderResult] = []

        # 1. Expire old spoof orders before new market activity.
        still_active_spoofs: list[tuple[int, int]] = []
        for expire_t, oid in self._active_spoofs:
            if t >= expire_t:
                self.engine.cancel_order(oid)
            else:
                still_active_spoofs.append((expire_t, oid))
        self._active_spoofs = still_active_spoofs

        # 2. Enqueue MM actions with configured latency and execute matured actions.
        if mm_actions:
            deliver_t = t + self.config.mm_latency_steps
            self._pending_mm_actions.append((deliver_t, list(mm_actions)))

        while self._pending_mm_actions and self._pending_mm_actions[0][0] <= t:
            _, matured_actions = self._pending_mm_actions.popleft()
            if self.halted:
                continue
            for act in matured_actions:
                res = self._execute_action(act, timestamp=t)
                if res is not None:
                    mm_results.append(res)
                    step_fills.extend(res.fills)

        # 3. Refresh background LP quotes around current fundamental.
        if not self.halted:
            snap_pre = self.engine.snapshot(depth=1, timestamp=t)
            mid_pre = snap_pre.mid_ticks if snap_pre.mid_ticks is not None else fundamental
            recent_ret = mid_pre - self._mid_history[0]
            ctx = FlowContext(
                step=t,
                fundamental=fundamental,
                future_fundamental=future_fundamental,
                best_bid=snap_pre.best_bid,
                best_ask=snap_pre.best_ask,
                mid=mid_pre,
                recent_return=recent_ret,
            )
            for act in generate_background_lp_actions(ctx, self._bg_rng):
                res = self._execute_action(act, timestamp=t)
                if res is not None:
                    step_fills.extend(res.fills)

            # 4. Generate and interleave adversarial & benign flows.
            # Spoofs enter first, then noise, momentum, and informed adverse selection.
            spoof_acts = generate_spoof_actions(
                ctx, self._flow_rng, self.config.spoof_rate * rparams.spoof_mult
            )
            for act in spoof_acts:
                res = self._execute_action(act, timestamp=t)
                if res is not None:
                    step_fills.extend(res.fills)
                    if res.rested:
                        self._active_spoofs.append(
                            (t + self.config.spoof_lifetime_steps, res.order_id)
                        )

            noise_acts = generate_noise_actions(
                ctx, self._flow_rng, self.config.noise_rate * rparams.noise_mult
            )
            momentum_acts = generate_momentum_actions(
                ctx, self._flow_rng, self.config.momentum_rate * rparams.momentum_mult
            )
            # Refresh touch before informed flow inspects quotes.
            for act in noise_acts + momentum_acts:
                res = self._execute_action(act, timestamp=t)
                if res is not None:
                    step_fills.extend(res.fills)

            snap_inf = self.engine.snapshot(depth=1, timestamp=t)
            inf_ctx = FlowContext(
                step=t,
                fundamental=fundamental,
                future_fundamental=future_fundamental,
                best_bid=snap_inf.best_bid,
                best_ask=snap_inf.best_ask,
                mid=snap_inf.mid_ticks if snap_inf.mid_ticks is not None else fundamental,
                recent_return=recent_ret,
            )
            informed_acts = generate_informed_actions(
                inf_ctx, self._flow_rng, self.config.informed_rate * rparams.informed_mult
            )
            for act in informed_acts:
                res = self._execute_action(act, timestamp=t)
                if res is not None:
                    step_fills.extend(res.fills)

        snap_post = self.engine.snapshot(depth=5, timestamp=t)
        mark = snap_post.mid_ticks if snap_post.mid_ticks is not None else fundamental
        self._mid_history.append(mark)
        self._all_fills.extend(step_fills)

        self.engine.book.validate_invariants()
        self.ledger.verify_conservation(mark_price=mark)

        mm_fills = tuple(
            f
            for f in step_fills
            if f.maker_trader_id == self.mm_trader_id or f.taker_trader_id == self.mm_trader_id
        )
        return MarketStepResult(
            step=t,
            regime=regime,
            fundamental=fundamental,
            snapshot=snap_post,
            mark_price=mark,
            fills=tuple(step_fills),
            mm_fills=mm_fills,
            mm_results=tuple(mm_results),
            halted=self.halted,
        )

    def _execute_action(self, act: SimOrderAction, timestamp: int) -> OrderResult | None:
        if act.kind == "CANCEL_ALL":
            self.engine.cancel_all(act.trader_id)
            return None
        if act.kind == "CANCEL":
            if act.cancel_order_id is not None:
                self.engine.cancel_order(act.cancel_order_id, trader_id=act.trader_id)
            return None
        if act.kind == "SUBMIT":
            assert act.side is not None
            res = self.engine.submit_order(
                trader_id=act.trader_id,
                side=act.side,
                qty=act.qty,
                price=act.price,
                order_type=act.order_type,
                timestamp=timestamp,
            )
            if res.fills:
                self.ledger.apply_fills(res.fills)
            return res
        raise ValueError(f"Unknown action kind: {act.kind}")

    def _build_latent_paths(self) -> tuple[list[float], list[Regime]]:
        total = self.config.steps + 10
        regimes: list[Regime] = [self.config.initial_regime]
        fundamentals: list[float] = [float(self.config.initial_mid_ticks)]

        all_regimes = [
            Regime.LOW_VOL,
            Regime.NORMAL,
            Regime.HIGH_VOL,
            Regime.TOXIC_BURST,
        ]
        # Regime transition weights favor spending most time in NORMAL, with bursts of toxicity/vol.
        weights = np.array([0.20, 0.45, 0.20, 0.15], dtype=float)
        weights /= weights.sum()

        cur_regime = self.config.initial_regime
        cur_f = float(self.config.initial_mid_ticks)
        for _ in range(1, total):
            if self._regime_rng.random() < self.config.regime_switch_prob:
                cur_regime = all_regimes[int(self._regime_rng.choice(len(all_regimes), p=weights))]
            regimes.append(cur_regime)

            rp = DEFAULT_REGIME_PARAMS[cur_regime]
            diff = float(self._regime_rng.normal(0.0, self.config.sigma_ticks * rp.sigma_mult))
            jump = 0.0
            if self._regime_rng.random() < self.config.jump_prob * rp.jump_prob_mult:
                sign = 1.0 if self._regime_rng.random() < 0.5 else -1.0
                mag = float(
                    self._regime_rng.exponential(self.config.jump_size_ticks)
                )
                jump = sign * max(2.0, mag)
            cur_f = max(50.0, cur_f + diff + jump)
            fundamentals.append(cur_f)

        return fundamentals, regimes


def make_mm_quote_actions(
    trader_id: str,
    bid_price: int | None,
    bid_qty: int,
    ask_price: int | None,
    ask_qty: int,
    order_type: OrderType = OrderType.POST_ONLY,
) -> list[SimOrderAction]:
    """Helper converting desired two-sided quotes into cancel-all + submit actions."""
    actions: list[SimOrderAction] = [
        SimOrderAction(trader_id=trader_id, kind="CANCEL_ALL", tag="mm_requote")
    ]
    if bid_price is not None and bid_qty > 0:
        actions.append(
            SimOrderAction(
                trader_id=trader_id,
                kind="SUBMIT",
                side=Side.BUY,
                qty=bid_qty,
                price=bid_price,
                order_type=order_type,
                tag="mm_bid",
            )
        )
    if ask_price is not None and ask_qty > 0:
        actions.append(
            SimOrderAction(
                trader_id=trader_id,
                kind="SUBMIT",
                side=Side.SELL,
                qty=ask_qty,
                price=ask_price,
                order_type=order_type,
                tag="mm_ask",
            )
        )
    return actions
