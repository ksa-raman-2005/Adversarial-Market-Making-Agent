"""Pydantic request/response schemas for the multi-user simulation service."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from mm.sim.scenarios import Split


class CreateSessionRequest(BaseModel):
    """Parameters to provision an isolated user simulation + agent session."""

    split: Split = Split.TEST
    scenario_index: int = Field(default=0, ge=0, le=999_999)
    steps: int = Field(default=300, ge=10, le=5_000)
    agent_type: Literal["adversarial", "baseline"] = "adversarial"
    stress_profile: str | None = None
    max_inventory: int = Field(default=25, ge=1, le=500)
    max_drawdown: float = Field(default=3_000.0, gt=0.0)
    step_delay_ms: float = Field(default=0.0, ge=0.0, le=250.0)


class SessionSummary(BaseModel):
    """Current state and summary metrics for one isolated session."""

    session_id: str
    status: Literal["created", "running", "stopped", "completed", "failed"]
    agent_type: Literal["adversarial", "baseline"]
    scenario_name: str
    split: str
    seed: int
    total_steps: int
    current_step: int
    position: int
    cash: float
    equity: float
    mark_price: float
    bid_price: int | None
    bid_qty: int
    ask_price: int | None
    ask_qty: int
    toxicity_score: float
    regime: str
    error: str | None = None


class SessionResultsResponse(BaseModel):
    """Full results payload returned by GET /sessions/{id}/results."""

    summary: SessionSummary
    pnl: float | None = None
    sharpe: float | None = None
    max_drawdown: float | None = None
    max_inventory: int | None = None
    avg_markout_ticks: float | None = None
    adverse_selection_loss: float | None = None
    fill_rate: float | None = None
    filled_lots: int | None = None
    quoted_lots: int | None = None
    invariant_ok: bool | None = None
