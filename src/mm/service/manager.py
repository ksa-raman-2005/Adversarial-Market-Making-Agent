"""Isolated multi-user session lifecycle, concurrency semaphore, and TTL cleanup."""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from mm.adapter import AdapterStepUpdate, LocalSimAdapter
from mm.evaluate import EpisodeMetrics, compute_episode_metrics
from mm.risk import ApprovedQuotes, RiskConfig, RiskGate
from mm.service.models import CreateSessionRequest, SessionResultsResponse, SessionSummary
from mm.sim import ScenarioConfig, generate_scenario
from mm.strategy import AdversarialMM, BaseMarketMaker, NaiveBaselineMM, StrategyConfig


@dataclass
class IsolatedSession:
    """Self-contained simulation + agent + risk-gate state for a single user session."""

    session_id: str
    request: CreateSessionRequest
    config: ScenarioConfig
    adapter: LocalSimAdapter
    strategy: BaseMarketMaker
    risk_gate: RiskGate
    risk_config: RiskConfig
    created_at: float
    last_active_at: float
    status: str = "created"
    current_state: AdapterStepUpdate | None = None
    last_quotes: ApprovedQuotes | None = None
    quoted_lots: int = 0
    history: list[AdapterStepUpdate] = field(default_factory=list)
    metrics: EpisodeMetrics | None = None
    error: str | None = None
    task: asyncio.Task[None] | None = None
    stop_requested: bool = False
    subscribers: set[asyncio.Queue[dict[str, Any]]] = field(default_factory=set)

    def to_summary(self) -> SessionSummary:
        state = self.current_state
        quotes = self.last_quotes
        tox = (
            self.strategy.last_toxicity.toxicity_score
            if isinstance(self.strategy, AdversarialMM)
            else 0.0
        )
        return SessionSummary(
            session_id=self.session_id,
            status=self.status,  # type: ignore[arg-type]
            agent_type=self.request.agent_type,
            scenario_name=self.config.name,
            split=self.config.split.value,
            seed=self.config.seed,
            total_steps=self.config.steps,
            current_step=state.step if state is not None else 0,
            position=state.position if state is not None else 0,
            cash=state.cash if state is not None else 0.0,
            equity=state.equity if state is not None else 0.0,
            mark_price=state.mark_price if state is not None else float(self.config.initial_mid_ticks),
            bid_price=quotes.bid_price if quotes is not None else None,
            bid_qty=quotes.bid_qty if quotes is not None else 0,
            ask_price=quotes.ask_price if quotes is not None else None,
            ask_qty=quotes.ask_qty if quotes is not None else 0,
            toxicity_score=tox,
            regime=state.regime if state is not None else self.config.initial_regime.value,
            error=self.error,
        )

    def build_ws_frame(self, state: AdapterStepUpdate, quotes: ApprovedQuotes) -> dict[str, Any]:
        tox = (
            self.strategy.last_toxicity.toxicity_score
            if isinstance(self.strategy, AdversarialMM)
            else 0.0
        )
        return {
            "session_id": self.session_id,
            "status": self.status,
            "step": state.step,
            "total_steps": self.config.steps,
            "regime": state.regime,
            "best_bid": state.snapshot.best_bid,
            "best_ask": state.snapshot.best_ask,
            "mark_price": state.mark_price,
            "quote": {
                "bid_price": quotes.bid_price,
                "bid_qty": quotes.bid_qty,
                "ask_price": quotes.ask_price,
                "ask_qty": quotes.ask_qty,
            },
            "fills": [
                {"fill_id": f.fill_id, "price": f.price, "qty": f.qty, "side": f.taker_side.value}
                for f in state.own_fills
            ],
            "position": state.position,
            "cash": state.cash,
            "equity": state.equity,
            "toxicity_score": tox,
        }


class SessionManager:
    """Manages isolated user sessions with semaphore-bounded execution and TTL cleanup."""

    def __init__(
        self,
        max_concurrent_runs: int = 16,
        session_ttl_s: float = 300.0,
        max_sessions: int = 500,
    ) -> None:
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent_runs))
        self.max_concurrent_runs = max(1, max_concurrent_runs)
        self.session_ttl_s = session_ttl_s
        self.max_sessions = max_sessions
        self._sessions: dict[str, IsolatedSession] = {}
        self._sweeper_task: asyncio.Task[None] | None = None

    def start_sweeper(self, interval_s: float = 5.0) -> None:
        """Start background TTL sweeper if not already running."""
        if self._sweeper_task is None or self._sweeper_task.done():
            self._sweeper_task = asyncio.create_task(self._sweep_loop(interval_s))

    async def shutdown(self) -> None:
        """Cancel background sweeper and all active session tasks."""
        if self._sweeper_task is not None and not self._sweeper_task.done():
            self._sweeper_task.cancel()
            try:
                await self._sweeper_task
            except asyncio.CancelledError:
                pass
        for session in list(self._sessions.values()):
            await self.stop_session(session.session_id)
        self._sessions.clear()

    def create_session(self, req: CreateSessionRequest) -> IsolatedSession:
        """Provision a fresh isolated simulator + strategy + risk gate instance."""
        self.cleanup_expired_sessions()
        if len(self._sessions) >= self.max_sessions:
            raise RuntimeError("Maximum active session capacity reached.")

        cfg = generate_scenario(
            split=req.split,
            index=req.scenario_index,
            steps=req.steps,
            stress_profile=req.stress_profile,
        )
        adapter = LocalSimAdapter(cfg, trader_id="mm")
        risk_cfg = RiskConfig(
            max_inventory=req.max_inventory,
            max_drawdown=req.max_drawdown,
            max_quote_size=10,
        )
        risk_gate = RiskGate(risk_cfg)
        strategy: BaseMarketMaker
        if req.agent_type == "baseline":
            strategy = NaiveBaselineMM(
                half_spread_ticks=2.0,
                quote_size=4,
                fallback_mid=float(cfg.initial_mid_ticks),
            )
        else:
            strategy = AdversarialMM(
                StrategyConfig(
                    max_inventory=req.max_inventory,
                    fallback_mid=float(cfg.initial_mid_ticks),
                )
            )

        now = time.monotonic()
        init_state = adapter.reset()
        strategy.reset()
        risk_gate.reset(initial_equity=init_state.equity)

        session_id = uuid.uuid4().hex[:12]
        session = IsolatedSession(
            session_id=session_id,
            request=req,
            config=cfg,
            adapter=adapter,
            strategy=strategy,
            risk_gate=risk_gate,
            risk_config=risk_cfg,
            created_at=now,
            last_active_at=now,
            current_state=init_state,
            history=[init_state],
        )
        self._sessions[session_id] = session
        return session

    def get_session(self, session_id: str) -> IsolatedSession:
        """Fetch an existing session or raise KeyError."""
        session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(f"Unknown session_id: {session_id}")
        session.last_active_at = time.monotonic()
        return session

    def list_sessions(self) -> list[SessionSummary]:
        """Return summaries of all non-expired sessions."""
        return [s.to_summary() for s in self._sessions.values()]

    async def start_session(self, session_id: str) -> IsolatedSession:
        """Start asynchronous execution of a created/stopped session."""
        session = self.get_session(session_id)
        if session.status == "running":
            return session
        if session.status in ("completed", "stopped", "failed"):
            # Re-initialize cleanly from initial seed for deterministic restart.
            init_state = session.adapter.reset()
            session.strategy.reset()
            session.risk_gate.reset(initial_equity=init_state.equity)
            session.history = [init_state]
            session.current_state = init_state
            session.last_quotes = None
            session.quoted_lots = 0
            session.metrics = None
            session.error = None

        session.stop_requested = False
        session.status = "running"
        session.task = asyncio.create_task(self._run_session_loop(session))
        return session

    async def stop_session(self, session_id: str) -> IsolatedSession:
        """Request stop and wait cleanly for the session runner to halt."""
        session = self.get_session(session_id)
        session.stop_requested = True
        if session.task is not None and not session.task.done():
            try:
                await session.task
            except asyncio.CancelledError:
                pass
        if session.status == "running":
            session.status = "stopped"
        return session

    def delete_session(self, session_id: str) -> None:
        """Remove a session and cancel any active task."""
        session = self._sessions.pop(session_id, None)
        if session is not None and session.task is not None and not session.task.done():
            session.stop_requested = True
            session.task.cancel()

    def get_results(self, session_id: str) -> SessionResultsResponse:
        """Return summary and computed metrics (final or in-progress)."""
        session = self.get_session(session_id)
        summary = session.to_summary()
        metrics = session.metrics
        if metrics is None and len(session.history) > 1:
            metrics = compute_episode_metrics(
                cfg=session.config,
                agent_name=session.request.agent_type,
                history=session.history,
                quoted_lots=session.quoted_lots,
                max_inventory_cap=session.risk_config.max_inventory,
            )
        if metrics is None:
            return SessionResultsResponse(summary=summary)
        return SessionResultsResponse(
            summary=summary,
            pnl=metrics.pnl,
            sharpe=metrics.sharpe,
            max_drawdown=metrics.max_drawdown,
            max_inventory=metrics.max_inventory,
            avg_markout_ticks=metrics.avg_markout_ticks,
            adverse_selection_loss=metrics.adverse_selection_loss,
            fill_rate=metrics.fill_rate,
            filled_lots=metrics.filled_lots,
            quoted_lots=metrics.quoted_lots,
            invariant_ok=metrics.invariant_ok,
        )

    def cleanup_expired_sessions(self) -> int:
        """Evict sessions idle longer than session_ttl_s. Returns count removed."""
        now = time.monotonic()
        expired = [
            sid
            for sid, s in self._sessions.items()
            if (now - s.last_active_at) > self.session_ttl_s and s.status != "running"
        ]
        for sid in expired:
            self.delete_session(sid)
        return len(expired)

    def subscribe(self, session_id: str) -> asyncio.Queue[dict[str, Any]]:
        """Attach a WebSocket telemetry queue to a session."""
        session = self.get_session(session_id)
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        session.subscribers.add(q)
        return q

    def unsubscribe(self, session_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        """Detach a WebSocket queue from a session."""
        session = self._sessions.get(session_id)
        if session is not None:
            session.subscribers.discard(q)

    async def _run_session_loop(self, session: IsolatedSession) -> None:
        try:
            async with self._semaphore:
                state = session.current_state
                assert state is not None
                delay_s = session.request.step_delay_ms / 1000.0
                step_count = 0

                while not state.done and not session.stop_requested:
                    proposal = session.strategy.on_step(state.to_observation())
                    approved = session.risk_gate.filter(
                        proposal=proposal,
                        position=state.position,
                        equity=state.equity,
                        snapshot=state.snapshot,
                        halted=state.halted,
                        own_resting_bids=state.own_resting_bids,
                        own_resting_asks=state.own_resting_asks,
                        open_bid_exposure=state.open_bid_exposure,
                        open_ask_exposure=state.open_ask_exposure,
                    )
                    session.last_quotes = approved
                    session.quoted_lots += approved.bid_qty + approved.ask_qty

                    state = session.adapter.apply_quotes(approved)
                    session.current_state = state
                    session.history.append(state)
                    session.last_active_at = time.monotonic()
                    step_count += 1

                    self._publish_frame(session, session.build_ws_frame(state, approved))

                    if delay_s > 0.0:
                        await asyncio.sleep(delay_s)
                    elif step_count % 20 == 0:
                        # Yield cooperatively so concurrent sessions interleave cleanly.
                        await asyncio.sleep(0)

                session.metrics = compute_episode_metrics(
                    cfg=session.config,
                    agent_name=session.request.agent_type,
                    history=session.history,
                    quoted_lots=session.quoted_lots,
                    max_inventory_cap=session.risk_config.max_inventory,
                )
                session.status = "stopped" if session.stop_requested else "completed"
                if session.last_quotes is not None:
                    self._publish_frame(
                        session,
                        {
                            **session.build_ws_frame(state, session.last_quotes),
                            "final": True,
                            "pnl": session.metrics.pnl,
                            "sharpe": session.metrics.sharpe,
                        },
                    )
        except asyncio.CancelledError:
            session.status = "stopped"
            raise
        except Exception as exc:  # pragma: no cover - defensive boundary
            session.status = "failed"
            session.error = str(exc)

    @staticmethod
    def _publish_frame(session: IsolatedSession, frame: dict[str, Any]) -> None:
        for q in list(session.subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(frame)
            except asyncio.QueueFull:
                pass

    async def _sweep_loop(self, interval_s: float) -> None:
        while True:
            await asyncio.sleep(interval_s)
            self.cleanup_expired_sessions()
