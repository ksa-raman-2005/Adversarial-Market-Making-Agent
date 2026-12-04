"""Async FastAPI multi-user simulation app with REST, WebSocket, and minimal dashboard."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from mm.service.manager import SessionManager
from mm.service.models import CreateSessionRequest, SessionResultsResponse, SessionSummary

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Yubi MM - Multi-User Adversarial Simulator</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; margin: 24px;
           background: #0f172a; color: #e2e8f0; }
    h1 { margin-bottom: 8px; }
    .row { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-bottom: 16px; }
    label { font-size: 13px; color: #94a3b8; }
    input, select, button { padding: 6px 10px; border-radius: 6px; border: 1px solid #334155;
                            background: #1e293b; color: #f8fafc; }
    button { cursor: pointer; background: #2563eb; border-color: #2563eb; font-weight: 600; }
    button.stop { background: #dc2626; border-color: #dc2626; }
    .grid { display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr));
            gap: 12px; margin-bottom: 16px; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 12px; }
    .card .k { font-size: 12px; color: #94a3b8; }
    .card .v { font-size: 20px; font-weight: 700; margin-top: 4px; }
    pre { background: #020617; border: 1px solid #1e293b; border-radius: 8px; padding: 12px;
          max-height: 260px; overflow: auto; font-size: 12px; }
  </style>
</head>
<body>
  <h1>Adversarial Market-Making Simulator</h1>
  <div class="row">
    <label>Split <select id="split"><option value="test">test</option>
      <option value="stress">stress</option><option value="val">val</option></select></label>
    <label>Agent <select id="agent"><option value="adversarial">adversarial</option>
      <option value="baseline">baseline</option></select></label>
    <label>Index <input id="idx" type="number" value="0" min="0" /></label>
    <label>Steps <input id="steps" type="number" value="300" min="20" max="2000" /></label>
    <label>Delay(ms) <input id="delay" type="number" value="10" min="0" max="100" /></label>
    <button onclick="createAndStart()">Create &amp; Start</button>
    <button class="stop" onclick="stopSession()">Stop</button>
  </div>
  <div class="grid">
    <div class="card"><div class="k">Session / Status</div><div class="v" id="st">-</div></div>
    <div class="card"><div class="k">Step / Regime</div><div class="v" id="step">-</div></div>
    <div class="card"><div class="k">Quote (Bid / Ask)</div><div class="v" id="quote">-</div></div>
    <div class="card"><div class="k">Inventory / Equity</div><div class="v" id="pnl">-</div></div>
  </div>
  <pre id="log">Ready.</pre>
  <script>
    let sid = null, ws = null;
    async function createAndStart() {
      if (ws) { ws.close(); ws = null; }
      const body = {
        split: document.getElementById('split').value,
        agent_type: document.getElementById('agent').value,
        scenario_index: Number(document.getElementById('idx').value),
        steps: Number(document.getElementById('steps').value),
        step_delay_ms: Number(document.getElementById('delay').value),
      };
      const res = await fetch('/sessions', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
      });
      const created = await res.json();
      sid = created.session_id;
      document.getElementById('st').textContent = sid + ' (created)';
      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      ws = new WebSocket(`${proto}//${location.host}/ws/sessions/${sid}`);
      ws.onmessage = (ev) => {
        const d = JSON.parse(ev.data);
        document.getElementById('st').textContent = `${sid} (${d.status})`;
        document.getElementById('step').textContent = `${d.step}/${d.total_steps} ${d.regime}`;
        const bStr = `${d.quote?.bid_price ?? '-'}x${d.quote?.bid_qty ?? 0}`;
        const aStr = `${d.quote?.ask_price ?? '-'}x${d.quote?.ask_qty ?? 0}`;
        document.getElementById('quote').textContent = `${bStr} / ${aStr}`;
        const eqStr = Number(d.equity).toFixed(1);
        document.getElementById('pnl').textContent = `pos=${d.position} eq=${eqStr}`;
        if (d.fills && d.fills.length) {
          const log = document.getElementById('log');
          const entry = `step ${d.step} fills: ` + JSON.stringify(d.fills);
          log.textContent = entry + "\\n" + log.textContent;
        }
      };
      await fetch(`/sessions/${sid}/start`, { method: 'POST' });
    }
    async function stopSession() {
      if (sid) await fetch(`/sessions/${sid}/stop`, { method: 'POST' });
    }
  </script>
</body>
</html>
"""


def create_app(
    max_concurrent_runs: int = 16,
    session_ttl_s: float = 300.0,
) -> FastAPI:
    """Construct a FastAPI app with isolated per-session simulation management."""
    manager = SessionManager(
        max_concurrent_runs=max_concurrent_runs,
        session_ttl_s=session_ttl_s,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        manager.start_sweeper()
        try:
            yield
        finally:
            await manager.shutdown()

    app = FastAPI(title="Yubi Adversarial Market-Making Service", lifespan=lifespan)
    app.state.manager = manager

    @app.get("/", response_class=HTMLResponse)
    async def dashboard() -> HTMLResponse:
        return HTMLResponse(DASHBOARD_HTML)

    @app.get("/health")
    async def health() -> dict[str, int | str]:
        return {
            "status": "ok",
            "active_sessions": len(manager.list_sessions()),
            "max_concurrent_runs": manager.max_concurrent_runs,
        }

    @app.post("/sessions", response_model=SessionSummary)
    async def create_session(req: CreateSessionRequest) -> SessionSummary:
        try:
            session = manager.create_session(req)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return session.to_summary()

    @app.get("/sessions", response_model=list[SessionSummary])
    async def list_sessions() -> list[SessionSummary]:
        return manager.list_sessions()

    @app.post("/sessions/{session_id}/start", response_model=SessionSummary)
    async def start_session(session_id: str) -> SessionSummary:
        try:
            session = await manager.start_session(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return session.to_summary()

    @app.post("/sessions/{session_id}/stop", response_model=SessionSummary)
    async def stop_session(session_id: str) -> SessionSummary:
        try:
            session = await manager.stop_session(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return session.to_summary()

    @app.get("/sessions/{session_id}/results", response_model=SessionResultsResponse)
    async def get_results(session_id: str) -> SessionResultsResponse:
        try:
            return manager.get_results(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/sessions/{session_id}")
    async def delete_session(session_id: str) -> dict[str, str]:
        manager.delete_session(session_id)
        return {"deleted": session_id}

    @app.websocket("/ws/sessions/{session_id}")
    async def ws_session_stream(websocket: WebSocket, session_id: str) -> None:
        try:
            session = manager.get_session(session_id)
        except KeyError:
            await websocket.close(code=4404)
            return

        await websocket.accept()
        queue = manager.subscribe(session_id)
        try:
            if session.current_state is not None:
                quotes = session.last_quotes or ApprovedQuotesFallback.empty()
                await websocket.send_json(session.build_ws_frame(session.current_state, quotes))
            while True:
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=0.5)
                    await websocket.send_json(frame)
                    if frame.get("final"):
                        break
                except TimeoutError:
                    if session.status in ("completed", "stopped", "failed") and queue.empty():
                        break
        except WebSocketDisconnect:
            pass
        finally:
            manager.unsubscribe(session_id, queue)

    return app


class ApprovedQuotesFallback:
    """Null-quote helper used for initial WebSocket handshake before first step."""

    @staticmethod
    def empty():
        from mm.risk import ApprovedQuotes

        return ApprovedQuotes(
            bid_price=None,
            bid_qty=0,
            ask_price=None,
            ask_qty=0,
            post_only=True,
        )


app = create_app()
