"""Online toxicity detection: VPIN, trade-sign autocorrelation, OFI, and markouts."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from mm.core.types import Fill, Side


@dataclass(frozen=True, slots=True)
class ToxicityMetrics:
    """Real-time microstructure toxicity indicators."""

    vpin: float  # [0, 1]
    ofi_norm: float  # [-1, 1]
    sign_autocorr: float  # [-1, 1]
    adverse_markout: float  # >= 0 (ticks of adverse post-fill drift)
    toxicity_score: float  # [0, 1] composite toxicity score


class ToxicityEstimator:
    """Causal online estimator of adverse selection and toxic order flow."""

    def __init__(
        self,
        mm_trader_id: str = "mm",
        vpin_buckets: int = 12,
        markout_horizon: int = 4,
        initial_bucket_vol: float = 20.0,
    ) -> None:
        self.mm_trader_id = mm_trader_id
        self.vpin_buckets = max(3, vpin_buckets)
        self.markout_horizon = max(1, markout_horizon)
        self._bucket_target_vol = max(4.0, initial_bucket_vol)

        # VPIN bucket state
        self._cur_buy_vol: float = 0.0
        self._cur_sell_vol: float = 0.0
        self._bucket_imbalances: deque[float] = deque(maxlen=self.vpin_buckets)

        # EWMA trade-flow imbalance & step volume
        self._signed_vol_ema: float = 0.0
        self._total_vol_ema: float = max(4.0, initial_bucket_vol * 0.5)
        self._step_vol_ema: float = 8.0

        # Lag-1 trade-sign autocorrelation
        self._prev_sign: float | None = None
        self._sign_prod_ema: float = 0.0
        self._sign_var_ema: float = 1.0

        # Short-horizon post-fill markout tracking: (eval_step, mm_side, fill_price)
        self._pending_markouts: deque[tuple[int, Side, int]] = deque()
        self._markout_ema: float = 0.0  # signed markout (negative = adverse selection)
        self._latest_metrics = ToxicityMetrics(0.0, 0.0, 0.0, 0.0, 0.0)

    @property
    def metrics(self) -> ToxicityMetrics:
        """Most recently computed ToxicityMetrics."""
        return self._latest_metrics

    def update(
        self,
        step: int,
        mid: float,
        market_fills: tuple[Fill, ...],
        own_fills: tuple[Fill, ...],
    ) -> ToxicityMetrics:
        """Update VPIN, OFI, sign autocorrelation, and realized markouts for this step."""
        step_buy = 0.0
        step_sell = 0.0

        for fill in market_fills:
            sign = 1.0 if fill.taker_side is Side.BUY else -1.0
            qty = float(fill.qty)
            if sign > 0:
                step_buy += qty
            else:
                step_sell += qty

            self._update_vpin(sign=sign, qty=qty)
            self._update_sign_autocorr(sign=sign)

        step_tot = step_buy + step_sell
        self._step_vol_ema = 0.90 * self._step_vol_ema + 0.10 * max(1.0, step_tot)
        # Adapt VPIN bucket size online to ~2.5 steps of average volume.
        self._bucket_target_vol = max(6.0, min(120.0, 2.5 * self._step_vol_ema))

        alpha_ofi = 0.25
        self._signed_vol_ema = (1.0 - alpha_ofi) * self._signed_vol_ema + alpha_ofi * (
            step_buy - step_sell
        )
        self._total_vol_ema = (1.0 - alpha_ofi) * self._total_vol_ema + alpha_ofi * max(
            1.0, step_tot
        )
        ofi_norm = max(-1.0, min(1.0, self._signed_vol_ema / max(1.0, self._total_vol_ema)))

        # Enqueue new MM fills for future markout evaluation (exclude self if ever passed).
        for fill in own_fills:
            mm_side = (
                fill.taker_side
                if fill.taker_trader_id == self.mm_trader_id
                else fill.taker_side.opposite
            )
            self._pending_markouts.append((step + self.markout_horizon, mm_side, fill.price))

        # Evaluate matured markout checks against current mid.
        while self._pending_markouts and self._pending_markouts[0][0] <= step:
            _, mm_side, fill_price = self._pending_markouts.popleft()
            signed_mo = (mid - fill_price) if mm_side is Side.BUY else (fill_price - mid)
            self._markout_ema = 0.80 * self._markout_ema + 0.20 * signed_mo

        # Gently decay markout EMA toward 0 when quiet so cool-downs can recover.
        if not own_fills and not self._pending_markouts:
            self._markout_ema *= 0.96

        vpin = (
            sum(self._bucket_imbalances) / len(self._bucket_imbalances)
            if self._bucket_imbalances
            else 0.0
        )
        sign_autocorr = max(-1.0, min(1.0, self._sign_prod_ema / max(0.1, self._sign_var_ema)))
        adverse_mo = max(0.0, -self._markout_ema)

        # Combine components into a smooth [0, 1] composite toxicity score.
        vpin_comp = max(0.0, min(1.0, (vpin - 0.30) / 0.50))
        ac_comp = max(0.0, min(1.0, (sign_autocorr - 0.12) / 0.45))
        ofi_comp = max(0.0, min(1.0, (abs(ofi_norm) - 0.25) / 0.55))
        mo_comp = max(0.0, min(1.0, adverse_mo / 3.0))

        toxicity_score = max(
            0.0,
            min(1.0, 0.28 * vpin_comp + 0.24 * ac_comp + 0.20 * ofi_comp + 0.28 * mo_comp),
        )
        self._latest_metrics = ToxicityMetrics(
            vpin=vpin,
            ofi_norm=ofi_norm,
            sign_autocorr=sign_autocorr,
            adverse_markout=adverse_mo,
            toxicity_score=toxicity_score,
        )
        return self._latest_metrics

    def _update_vpin(self, sign: float, qty: float) -> None:
        rem = qty
        while rem > 0.0:
            cur_vol = self._cur_buy_vol + self._cur_sell_vol
            space = max(1e-6, self._bucket_target_vol - cur_vol)
            take = min(rem, space)
            if sign > 0:
                self._cur_buy_vol += take
            else:
                self._cur_sell_vol += take
            rem -= take

            tot = self._cur_buy_vol + self._cur_sell_vol
            if tot >= self._bucket_target_vol - 1e-6:
                imb = abs(self._cur_buy_vol - self._cur_sell_vol) / max(1e-6, tot)
                self._bucket_imbalances.append(imb)
                self._cur_buy_vol = 0.0
                self._cur_sell_vol = 0.0

    def _update_sign_autocorr(self, sign: float) -> None:
        if self._prev_sign is not None:
            alpha = 0.08
            self._sign_prod_ema = (1.0 - alpha) * self._sign_prod_ema + alpha * (
                sign * self._prev_sign
            )
            self._sign_var_ema = (1.0 - alpha) * self._sign_var_ema + alpha * (sign * sign)
        self._prev_sign = sign
