"""HTTP contract using ASGI transport and the actual MCP analytics server."""

import asyncio

import httpx
import pytest

from infera.chat_api import SessionStore, create_app
from test_mcp_protocol import mcp_url


def test_scripted_http_flow_and_reset(mcp_url):
    async def check():
        app = create_app(provider_mode="scripted", mcp_url=mcp_url)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/api/health")).json() == {"status": "ok", "provider_mode": "scripted"}
            assert (await client.get("/api/ready")).status_code == 200
            first = (await client.post("/api/chat", json={
                "question": "Run the offline recommendation", "scenario": "cheapest_single_gpu"})).json()
            assert first["status"] == "success"
            assert first["provider_mode"] == "scripted"
            assert first["evidence"][0]["rows"][0]["run_id"] == "89d871970999"
            assert len(first["request_id"]) == 32
            assert first["tool_executions"][0]["tool_result_status"] == "success"
            assert "validated_arguments" not in first["tool_executions"][0]
            session_id = first["session_id"]

            follow = (await client.post("/api/chat", json={
                "question": "Change only TTFT to 150 ms", "scenario": "revise_ttft",
                "session_id": session_id})).json()
            assert follow["evidence"][0]["rows"][0]["run_id"] == "23f0b13a6567"
            assert follow["evidence"][0]["applied_constraints"]["min_request_throughput"] == 5

            cost = (await client.post("/api/chat", json={
                "question": "Estimate its cost", "scenario": "cost", "session_id": session_id})).json()
            assert cost["status"] == "success"
            assert cost["evidence"][0]["rows"][0]["run_id"] == "23f0b13a6567"

            reset = await client.post("/api/session/reset", json={"session_id": session_id})
            assert reset.json()["status"] == "reset"
            unavailable = await client.post("/api/chat", json={
                "question": "Revise", "scenario": "revise_ttft", "session_id": session_id})
            assert unavailable.status_code == 409

            second = (await client.post("/api/chat", json={
                "question": "Independent session", "scenario": "cheapest_single_gpu"})).json()
            assert second["session_id"] != session_id
    asyncio.run(check())


def test_production_never_falls_back_without_key(monkeypatch, mcp_url):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)

    async def check():
        app = create_app(provider_mode="sarvam", mcp_url=mcp_url)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/api/health")).status_code == 200
            assert (await client.get("/api/ready")).status_code == 503
            response = await client.post("/api/chat", json={"question": "Find a run"})
            assert response.status_code == 503
            assert "SARVAM_API_KEY" not in response.text
    asyncio.run(check())


def test_session_expiry_capacity_and_locking(mcp_url):
    now = [100.0]
    store = SessionStore(ttl_seconds=5, max_sessions=1, clock=lambda: now[0])

    async def check():
        session_id, record = await store.acquire()
        with pytest.raises(OverflowError):
            await store.acquire()
        app = create_app(provider_mode="scripted", mcp_url=mcp_url, store=store)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            await record.lock.acquire()
            task = asyncio.create_task(client.post("/api/chat", json={
                "question": "First turn", "scenario": "cheapest_single_gpu", "session_id": session_id}))
            await asyncio.sleep(0.05)
            assert not task.done()
            record.lock.release()
            assert (await task).status_code == 200
            now[0] += 6
            assert (await client.post("/api/chat", json={
                "question": "Expired turn", "scenario": "catalog", "session_id": session_id})).status_code == 404
    asyncio.run(check())
