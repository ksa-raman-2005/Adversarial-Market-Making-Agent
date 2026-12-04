"""Adversarial market-making strategy: Avellaneda-Stoikov pricing + online toxicity defenses."""
from __future__ import annotations

import math
from dataclasses import dataclass

from mm.strategy.base import BaseMarketMaker, MarketObservation, QuoteProposal
from mm.strategy.toxicity import ToxicityEstimator, ToxicityMetrics


@dataclass(frozen=True, slots=True)
class StrategyConfig:
    """Configuration and safe online-adaptation bounds for AdversarialMM."""

    mm_trader_id: str = "mm"
    max_inventory: int = 25
    base_quote_size: int = 4
    min_quote_size: int = 1
    min_half_spread_ticks: float = 2.0
    max_half_spread_ticks: float = 16.0
    gamma_init: float = 0.06
    gamma_bounds: tuple[float, float] = (0.02, 0.25)
    kappa_init: float = 0.65
    kappa_bounds: tuple[float, float] = (0.20, 1.80)
    horizon_tau: float = 4.0
    spread_toxicity_mult: float = 2.8
    ofi_skew_weight: float = 1.25
    pull_toxicity_threshold: float = 0.72
    one_sided_ofi_threshold: float = 0.48
    cooldown_steps: int = 3
    fallback_mid: float = 10_000.0


class AdversarialMM(BaseMarketMaker):
    """Avellaneda-Stoikov market maker with live toxicity defense & online adaptation."""

    def __init__(self, config: StrategyConfig | None = None) -> None:
        self.cfg = config if config is not None else StrategyConfig()
        self.toxicity = ToxicityEstimator(mm_trader_id=self.cfg.mm_trader_id)
        self.gamma: float = self.cfg.gamma_init
        self.kappa: float = self.cfg.kappa_init
        self._last_mid: float | None = None
        self._sigma2_ema: float = 1.0
        self._cooldown_remaining: int = 0
        self._fill_rate_ema: float = 0.25

    def reset(self) -> None:
        self.toxicity = ToxicityEstimator(mm_trader_id=self.cfg.mm_trader_id)
        self.gamma = self.cfg.gamma_init
        self.kappa = self.cfg.kappa_init
        self._last_mid = None
        self._sigma2_ema = 1.0
        self._cooldown_remaining = 0
        self._fill_rate_ema = 0.25

    @property
    def last_toxicity(self) -> ToxicityMetrics:
        """Latest toxicity telemetry."""
        return self.toxicity.metrics

    @property
    def current_sigma(self) -> float:
        """Current EWMA tick volatility estimate."""
        return math.sqrt(max(0.15, self._sigma2_ema))

    def on_step(self, obs: MarketObservation) -> QuoteProposal:
        if obs.halted:
            return QuoteProposal(None, 0.0, None, 0.0, reason="halted")

        mid = self._resolve_mid(obs)
        if self._last_mid is not None:
            dm = mid - self._last_mid
            # Huber-clipped squared innovation so isolated jumps don't blow up sigma^2.
            dm_clipped = max(-6.0, min(6.0, dm))
            self._sigma2_ema = 0.90 * self._sigma2_ema + 0.10 * (dm_clipped * dm_clipped)
        self._last_mid = mid

        tox = self.toxicity.update(
            step=obs.step,
            mid=mid,
            market_fills=obs.recent_market_fills,
            own_fills=obs.own_fills,
        )

        # Online bounded parameter adaptation driven by realized markout and fill flow.
        self._adapt_parameters(obs=obs, tox=tox)

        # Cool-down trigger on extreme toxicity spikes.
        if tox.toxicity_score >= self.cfg.pull_toxicity_threshold:
            self._cooldown_remaining = max(self._cooldown_remaining, self.cfg.cooldown_steps)

        if self._cooldown_remaining > 0:
            self._cooldown_remaining -= 1
            # During cool-down, allow only inventory-reducing defensive quote if heavily loaded.
            if abs(obs.position) >= max(4, self.cfg.max_inventory // 3):
                return self._inventory_unwind_quote(mid=mid, pos=obs.position, tox=tox)
            return QuoteProposal(None, 0.0, None, 0.0, reason="toxicity_cooldown")

        # Avellaneda-Stoikov reservation price & optimal half-spread (using trade flow, not L2 spoof depth).
        sigma2 = max(0.20, self._sigma2_ema)
        sigma = math.sqrt(sigma2)
        tau = self.cfg.horizon_tau

        as_half_spread = (
            0.5 * self.gamma * sigma2 * tau
            + (1.0 / max(1e-6, self.gamma)) * math.log1p(self.gamma / max(1e-6, self.kappa))
        )
        tox_mult = 1.0 + self.cfg.spread_toxicity_mult * tox.toxicity_score
        base_half = max(
            self.cfg.min_half_spread_ticks,
            min(self.cfg.max_half_spread_ticks, as_half_spread * tox_mult),
        )

        # Bound inventory skew to < 70% of half-spread so a vol spike never inverts quotes across mid.
        raw_inv_skew = obs.position * self.gamma * sigma2 * tau * 0.5
        max_skew = 0.70 * base_half
        inv_skew = max(-max_skew, min(max_skew, raw_inv_skew))

        # Modest causal OFI drift adjustment (immune to resting spoofs because OFI uses executed trades).
        flow_shift = max(-2.0, min(2.0, 0.5 * self.cfg.ofi_skew_weight * tox.ofi_norm * sigma))
        reservation_price = mid - inv_skew + flow_shift

        # Asymmetric adverse-selection buffer against directional toxic sweep.
        bid_extra = max(0.0, -tox.ofi_norm) * 2.5 * tox.toxicity_score
        ask_extra = max(0.0, tox.ofi_norm) * 2.5 * tox.toxicity_score

        bid_price: float | None = reservation_price - (base_half + bid_extra)
        ask_price: float | None = reservation_price + (base_half + ask_extra)

        # Size tapering with toxicity and inventory utilization.
        inv_ratio = abs(obs.position) / max(1, self.cfg.max_inventory)
        tox_scale = max(0.25, 1.0 - 0.70 * tox.toxicity_score)
        base_sz = self.cfg.base_quote_size * tox_scale * max(0.25, 1.0 - 0.5 * inv_ratio)

        bid_sz = base_sz * (0.5 if obs.position > 0 else 1.15)
        ask_sz = base_sz * (0.5 if obs.position < 0 else 1.15)

        bid_qty = max(float(self.cfg.min_quote_size), bid_sz)
        ask_qty = max(float(self.cfg.min_quote_size), ask_sz)

        # One-sided pulling if strong directional toxicity threatens passive resting side.
        reason = "as_normal"
        if tox.toxicity_score > 0.45:
            if tox.ofi_norm >= self.cfg.one_sided_ofi_threshold and obs.position <= 0:
                ask_price = None
                ask_qty = 0.0
                reason = "pull_ask_toxic_buy_flow"
            elif tox.ofi_norm <= -self.cfg.one_sided_ofi_threshold and obs.position >= 0:
                bid_price = None
                bid_qty = 0.0
                reason = "pull_bid_toxic_sell_flow"

        return QuoteProposal(
            bid_price=bid_price,
            bid_qty=bid_qty,
            ask_price=ask_price,
            ask_qty=ask_qty,
            post_only=True,
            reason=reason,
        )

    def _inventory_unwind_quote(
        self, mid: float, pos: int, tox: ToxicityMetrics
    ) -> QuoteProposal:
        sigma = self.current_sigma
        offset = max(self.cfg.min_half_spread_ticks, 1.5 * sigma + 1.5 * tox.adverse_markout)
        qty = float(max(self.cfg.min_quote_size, min(self.cfg.base_quote_size, abs(pos) // 2)))
        if pos > 0:
            return QuoteProposal(
                bid_price=None,
                bid_qty=0.0,
                ask_price=mid + offset,
                ask_qty=qty,
                post_only=True,
                reason="cooldown_unwind_long",
            )
        return QuoteProposal(
            bid_price=mid - offset,
            bid_qty=qty,
            ask_price=None,
            ask_qty=0.0,
            post_only=True,
            reason="cooldown_unwind_short",
        )

    def _adapt_parameters(self, obs: MarketObservation, tox: ToxicityMetrics) -> None:
        got_fill = 1.0 if obs.own_fills else 0.0
        self._fill_rate_ema = 0.95 * self._fill_rate_ema + 0.05 * got_fill

        g_lo, g_hi = self.cfg.gamma_bounds
        k_lo, k_hi = self.cfg.kappa_bounds

        # When adverse markouts or toxicity climb, raise risk aversion and lower kappa (wider quotes).
        # When flow is benign and fill rate is low, gently tighten within safe bounds.
        if tox.adverse_markout > 0.6 or tox.toxicity_score > 0.45:
            self.gamma = min(g_hi, self.gamma + 0.008 * (0.5 + tox.toxicity_score))
            self.kappa = max(k_lo, self.kappa - 0.025 * (0.5 + tox.toxicity_score))
        else:
            target_gamma = self.cfg.gamma_init if self._fill_rate_ema >= 0.12 else g_lo * 1.5
            target_kappa = self.cfg.kappa_init if self._fill_rate_ema >= 0.12 else k_hi * 0.85
            self.gamma += 0.03 * (target_gamma - self.gamma)
            self.kappa += 0.03 * (target_kappa - self.kappa)
            self.gamma = max(g_lo, min(g_hi, self.gamma))
            self.kappa = max(k_lo, min(k_hi, self.kappa))

    def _resolve_mid(self, obs: MarketObservation) -> float:
        snap = obs.snapshot
        bb, ba = snap.best_bid, snap.best_ask
        invalid_feed = (
            (bb is not None and bb <= 0)
            or (ba is not None and ba <= 0)
            or (bb is not None and ba is not None and bb >= ba)
        )
        if not invalid_feed:
            if bb is not None and ba is not None:
                return 0.5 * (bb + ba)
            if bb is not None:
                return float(bb) + self.cfg.min_half_spread_ticks
            if ba is not None:
                return float(ba) - self.cfg.min_half_spread_ticks
        if self._last_mid is not None:
            return self._last_mid
        return self.cfg.fallback_mid
