"""Scenario configurations, volatility regimes, and disjoint train/val/test/stress seeds."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from mm.core.rng import derive_seed, make_rng


class Split(str, Enum):
    """Dataset split with strictly disjoint seed ranges to prevent overfitting."""

    TRAIN = "train"
    VAL = "val"
    TEST = "test"
    STRESS = "stress"


SEED_RANGES: dict[Split, tuple[int, int]] = {
    Split.TRAIN: (1_000_000, 1_999_999),
    Split.VAL: (2_000_000, 2_999_999),
    Split.TEST: (3_000_000, 3_999_999),
    Split.STRESS: (4_000_000, 4_999_999),
}


class Regime(str, Enum):
    """Latent market volatility and toxicity regime."""

    LOW_VOL = "LOW_VOL"
    NORMAL = "NORMAL"
    HIGH_VOL = "HIGH_VOL"
    TOXIC_BURST = "TOXIC_BURST"


@dataclass(frozen=True, slots=True)
class RegimeParams:
    """Microstructure multipliers active while in a specific regime."""

    sigma_mult: float
    jump_prob_mult: float
    noise_mult: float
    informed_mult: float
    momentum_mult: float
    spoof_mult: float


DEFAULT_REGIME_PARAMS: dict[Regime, RegimeParams] = {
    Regime.LOW_VOL: RegimeParams(0.6, 0.4, 1.1, 0.5, 0.6, 0.7),
    Regime.NORMAL: RegimeParams(1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
    Regime.HIGH_VOL: RegimeParams(2.1, 2.5, 1.2, 1.6, 1.8, 1.4),
    Regime.TOXIC_BURST: RegimeParams(1.8, 3.2, 0.8, 3.0, 2.2, 2.4),
}


@dataclass(frozen=True, slots=True)
class ScenarioConfig:
    """Full parameter specification for a deterministic simulated market episode."""

    name: str
    split: Split
    seed: int
    steps: int = 1_000
    initial_mid_ticks: int = 10_000
    mm_latency_steps: int = 1
    maker_fee_bps: int = -1
    taker_fee_bps: int = 3
    sigma_ticks: float = 0.85
    jump_prob: float = 0.025
    jump_size_ticks: float = 5.5
    noise_rate: float = 2.6
    informed_rate: float = 0.45
    momentum_rate: float = 0.40
    spoof_rate: float = 0.30
    spoof_lifetime_steps: int = 2
    regime_switch_prob: float = 0.03
    initial_regime: Regime = Regime.NORMAL
    stress_profile: str = "balanced"

    def __post_init__(self) -> None:
        lo, hi = SEED_RANGES[self.split]
        if not (lo <= self.seed <= hi):
            raise ValueError(
                f"Seed {self.seed} outside allowed range [{lo}, {hi}] for split {self.split.value}"
            )
        if self.steps <= 0:
            raise ValueError("steps must be positive")
        if self.initial_mid_ticks <= 100:
            raise ValueError("initial_mid_ticks must be > 100")
        if self.mm_latency_steps < 0:
            raise ValueError("mm_latency_steps must be >= 0")


def split_seed(split: Split, index: int) -> int:
    """Return a valid deterministic seed inside the disjoint range for split."""
    if index < 0:
        raise ValueError("index must be >= 0")
    lo, hi = SEED_RANGES[split]
    span = hi - lo + 1
    return lo + (index % span)


def generate_scenario(
    split: Split,
    index: int = 0,
    steps: int = 1_000,
    stress_profile: str | None = None,
    name: str | None = None,
) -> ScenarioConfig:
    """Dynamically sample a fresh ScenarioConfig at runtime from the split's seed range."""
    seed = split_seed(split, index)
    rng = make_rng(derive_seed(seed, "scenario_cfg"))

    base_mid = int(rng.integers(8_000, 15_001))
    profile = stress_profile or ("balanced" if split is not Split.STRESS else (
        ["toxic_storm", "high_vol_flash", "spoof_heavy", "high_latency"][index % 4]
    ))

    if profile == "toxic_storm":
        return ScenarioConfig(
            name=name or f"{split.value}_{profile}_{index}",
            split=split,
            seed=seed,
            steps=steps,
            initial_mid_ticks=base_mid,
            mm_latency_steps=int(rng.integers(1, 3)),
            sigma_ticks=float(rng.uniform(1.1, 1.7)),
            jump_prob=float(rng.uniform(0.04, 0.08)),
            jump_size_ticks=float(rng.uniform(6.0, 10.0)),
            noise_rate=float(rng.uniform(1.8, 2.6)),
            informed_rate=float(rng.uniform(0.85, 1.35)),
            momentum_rate=float(rng.uniform(0.60, 1.10)),
            spoof_rate=float(rng.uniform(0.35, 0.65)),
            spoof_lifetime_steps=int(rng.integers(1, 3)),
            regime_switch_prob=0.05,
            initial_regime=Regime.TOXIC_BURST,
            stress_profile=profile,
        )
    if profile == "high_vol_flash":
        return ScenarioConfig(
            name=name or f"{split.value}_{profile}_{index}",
            split=split,
            seed=seed,
            steps=steps,
            initial_mid_ticks=base_mid,
            mm_latency_steps=int(rng.integers(1, 3)),
            sigma_ticks=float(rng.uniform(1.4, 2.2)),
            jump_prob=float(rng.uniform(0.05, 0.09)),
            jump_size_ticks=float(rng.uniform(7.0, 12.0)),
            noise_rate=float(rng.uniform(2.2, 3.2)),
            informed_rate=float(rng.uniform(0.65, 1.05)),
            momentum_rate=float(rng.uniform(0.80, 1.35)),
            spoof_rate=float(rng.uniform(0.25, 0.50)),
            spoof_lifetime_steps=2,
            regime_switch_prob=0.06,
            initial_regime=Regime.HIGH_VOL,
            stress_profile=profile,
        )
    if profile == "spoof_heavy":
        return ScenarioConfig(
            name=name or f"{split.value}_{profile}_{index}",
            split=split,
            seed=seed,
            steps=steps,
            initial_mid_ticks=base_mid,
            mm_latency_steps=1,
            sigma_ticks=float(rng.uniform(0.8, 1.3)),
            jump_prob=float(rng.uniform(0.025, 0.05)),
            jump_size_ticks=float(rng.uniform(4.5, 8.0)),
            noise_rate=float(rng.uniform(2.0, 3.0)),
            informed_rate=float(rng.uniform(0.50, 0.85)),
            momentum_rate=float(rng.uniform(0.45, 0.75)),
            spoof_rate=float(rng.uniform(0.90, 1.50)),
            spoof_lifetime_steps=int(rng.integers(1, 3)),
            regime_switch_prob=0.04,
            initial_regime=Regime.NORMAL,
            stress_profile=profile,
        )
    if profile == "high_latency":
        return ScenarioConfig(
            name=name or f"{split.value}_{profile}_{index}",
            split=split,
            seed=seed,
            steps=steps,
            initial_mid_ticks=base_mid,
            mm_latency_steps=3,
            sigma_ticks=float(rng.uniform(0.9, 1.4)),
            jump_prob=float(rng.uniform(0.03, 0.06)),
            jump_size_ticks=float(rng.uniform(5.0, 8.5)),
            noise_rate=float(rng.uniform(2.2, 3.2)),
            informed_rate=float(rng.uniform(0.55, 0.90)),
            momentum_rate=float(rng.uniform(0.50, 0.85)),
            spoof_rate=float(rng.uniform(0.30, 0.55)),
            spoof_lifetime_steps=2,
            regime_switch_prob=0.04,
            initial_regime=Regime.NORMAL,
            stress_profile=profile,
        )

    return ScenarioConfig(
        name=name or f"{split.value}_balanced_{index}",
        split=split,
        seed=seed,
        steps=steps,
        initial_mid_ticks=base_mid,
        mm_latency_steps=int(rng.integers(1, 3)),
        sigma_ticks=float(rng.uniform(0.7, 1.15)),
        jump_prob=float(rng.uniform(0.02, 0.045)),
        jump_size_ticks=float(rng.uniform(4.5, 7.5)),
        noise_rate=float(rng.uniform(2.2, 3.4)),
        informed_rate=float(rng.uniform(0.35, 0.70)),
        momentum_rate=float(rng.uniform(0.30, 0.65)),
        spoof_rate=float(rng.uniform(0.25, 0.55)),
        spoof_lifetime_steps=2,
        regime_switch_prob=0.03,
        initial_regime=Regime.NORMAL,
        stress_profile="balanced",
    )
