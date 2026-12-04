"""Tests for M5 multi-user FastAPI service, WebSocket streaming, TTL, and 50-session load."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from starlette.testclient import TestClient

from mm.service import create_app


def test_dashboard_health_and_websocket_stream() -> None:
    app = create_app(max_concurrent_runs=4, session_ttl_s=60.0)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        dash = client.get("/")
        assert dash.status_code == 200
        assert "Adversarial Market-Making Simulator" in dash.text

        created = client.post(
            "/sessions",
            json={"split": "test", "scenario_index": 0, "steps": 40, "step_delay_ms": 2.0},
        )
        assert created.status_code == 200
        sid = created.json()["session_id"]

        with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
            first_msg = ws.receive_json()
            assert first_msg["session_id"] == sid
            assert client.post(f"/sessions/{sid}/start").status_code == 200
            frames = [first_msg]
            while True:
                msg = ws.receive_json()
                frames.append(msg)
                if msg.get("final"):
                    break
            assert any("quote" in f and "equity" in f for f in frames)
            assert frames[-1]["step"] == 40

        res = client.get(f"/sessions/{sid}/results")
        assert res.status_code == 200
        body = res.json()
        assert body["summary"]["status"] == "completed"
        assert body["invariant_ok"] is True

        assert client.get("/sessions/nonexistent/results").status_code == 404


def test_session_stop_and_ttl_cleanup() -> None:
    app = create_app(max_concurrent_runs=4, session_ttl_s=0.05)
    manager = app.state.manager

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post(
                "/sessions",
                json={"split": "val", "scenario_index": 1, "steps": 200, "step_delay_ms": 5.0},
            )
            sid = r.json()["session_id"]
            await client.post(f"/sessions/{sid}/start")
            await asyncio.sleep(0.03)
            stopped = await client.post(f"/sessions/{sid}/stop")
            assert stopped.status_code == 200
            assert stopped.json()["status"] in ("stopped", "completed")

            await asyncio.sleep(0.08)
            evicted = manager.cleanup_expired_sessions()
            assert evicted >= 1
            assert (await client.get(f"/sessions/{sid}/results")).status_code == 404

    asyncio.run(scenario())


@pytest.mark.parametrize("num_sessions", [50])
def test_50_concurrent_sessions_isolated_and_deterministic(num_sessions: int) -> None:
    """Load test: 50 concurrent sessions run under semaphore with identical per-seed outputs."""
    app = create_app(max_concurrent_runs=10, session_ttl_s=120.0)

    async def run_load() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 25 unique configurations, each instantiated twice to verify deterministic isolation.
            configs = [
                {
                    "split": "stress" if (i % 5 == 0) else "test",
                    "scenario_index": i % 10,
                    "steps": 120,
                    "agent_type": "baseline" if (i % 4 == 0) else "adversarial",
                    "step_delay_ms": 0.0,
                }
                for i in range(num_sessions // 2)
            ] * 2

            create_resps = await asyncio.gather(
                *[client.post("/sessions", json=cfg) for cfg in configs]
            )
            assert all(r.status_code == 200 for r in create_resps)
            sids = [r.json()["session_id"] for r in create_resps]
            assert len(set(sids)) == num_sessions

            start_resps = await asyncio.gather(
                *[client.post(f"/sessions/{sid}/start") for sid in sids]
            )
            assert all(r.status_code == 200 for r in start_resps)

            # Poll until all 50 sessions complete.
            deadline = time.monotonic() + 30.0
            results: dict[str, dict] = {}
            while len(results) < num_sessions and time.monotonic() < deadline:
                pending = [sid for sid in sids if sid not in results]
                checks = await asyncio.gather(
                    *[client.get(f"/sessions/{sid}/results") for sid in pending]
                )
                for sid, resp in zip(pending, checks, strict=True):
                    data = resp.json()
                    if data["summary"]["status"] == "completed":
                        results[sid] = data
                if len(results) < num_sessions:
                    await asyncio.sleep(0.05)

            assert len(results) == num_sessions
            for sid in sids:
                data = results[sid]
                assert data["invariant_ok"] is True
                assert data["summary"]["current_step"] == 120

            # Verify first half and second half (identical configs) produced identical results.
            half = num_sessions // 2
            for i in range(half):
                a = results[sids[i]]
                b = results[sids[i + half]]
                assert a["summary"]["seed"] == b["summary"]["seed"]
                assert a["pnl"] == b["pnl"]
                assert a["sharpe"] == b["sharpe"]
                assert a["max_inventory"] == b["max_inventory"]
                assert a["filled_lots"] == b["filled_lots"]
                assert a["adverse_selection_loss"] == b["adverse_selection_loss"]

    asyncio.run(run_load())
