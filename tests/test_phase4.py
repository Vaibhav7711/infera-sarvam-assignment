"""Phase 4: Groq provider, browser API contract and web-client serving."""

import asyncio
import json

import httpx
import pytest

from infera import chat_api
from infera.agent import AgentSession
from infera.chat_api import SessionStore, create_app
from infera.groq_provider import GroqProvider
from infera.mcp_gateway import MCPGateway
from infera.openai_compatible import ProviderRateLimited
from infera.provider import ModelReply
from infera.providers import make_provider
from test_agent import ScriptedProvider, call, run
from test_mcp_protocol import mcp_url


def completion(**message):
    return {"id": "c", "object": "chat.completion", "created": 1, "model": "openai/gpt-oss-120b",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", **message}}]}


def groq_with(handler):
    return GroqProvider("test-groq-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def complete(provider, timeout=5):
    async def check():
        try:
            return await provider.complete([{"role": "user", "content": "hi"}], [], timeout=timeout)
        finally:
            await provider.close()
    return asyncio.run(check())


def test_groq_request_shape_and_no_reasoning_requested():
    seen = []

    def handler(request):
        seen.append((request, json.loads(request.content)))
        return httpx.Response(200, json=completion(content="Hello."))

    reply = complete(groq_with(handler))
    assert reply.content == "Hello."
    request, body = seen[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-groq-key"
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["include_reasoning"] is False
    assert body["max_tokens"] == 4096


def test_groq_requires_its_own_key_and_never_falls_back(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "a-sarvam-key")
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        make_provider("groq", "catalog")
    with pytest.raises(ValueError):
        make_provider("openai", "catalog")


def test_short_rate_limit_is_retried_and_long_one_is_surfaced():
    responses = [httpx.Response(429, headers={"retry-after": "0.01"}, json={"error": {"message": "slow"}}),
                 httpx.Response(200, json=completion(content="Recovered."))]
    assert complete(groq_with(lambda request: responses.pop(0))).content == "Recovered."

    with pytest.raises(ProviderRateLimited) as raised:
        complete(groq_with(lambda request: httpx.Response(
            429, headers={"retry-after": "30"}, json={"error": {"message": "slow"}})))
    assert raised.value.retry_after == 30


def test_groq_duration_reset_header_and_tool_use_failure_retry():
    with pytest.raises(ProviderRateLimited) as raised:
        complete(groq_with(lambda request: httpx.Response(
            429, headers={"x-ratelimit-reset-tokens": "1m2.5s"}, json={"error": {"message": "slow"}})))
    assert raised.value.retry_after == 62.5

    responses = [httpx.Response(400, json={"error": {"code": "tool_use_failed", "message": "bad call"}}),
                 httpx.Response(200, json=completion(content="Second attempt."))]
    assert complete(groq_with(lambda request: responses.pop(0))).content == "Second attempt."


def test_rate_limited_turn_preserves_committed_analysis(mcp_url):
    session = AgentSession()
    first = run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1})]),
        ModelReply(content="Measured shortlist."),
    ]), mcp_url, session=session)
    assert first.status == "success"
    committed = (session.active_constraints, [row["run_id"] for row in session.active_selection])

    limited = run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {"operation": "revise", "max_p99_ttft_ms": 100})]),
        ProviderRateLimited(20),
    ]), mcp_url, session=session)
    assert limited.status == "rate_limited"
    assert "20 seconds" in limited.answer
    assert (session.active_constraints, [row["run_id"] for row in session.active_selection]) == committed


def test_explanation_is_separate_and_withheld_when_it_contains_numbers(mcp_url):
    prose = run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1})]),
        ModelReply(content="Validate this shortlist under your own traffic before committing."),
    ]), mcp_url)
    assert prose.explanation == "Validate this shortlist under your own traffic before committing."
    assert prose.answer.endswith("Explanation: " + prose.explanation)

    numeric = run(ScriptedProvider([
        ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1})]),
        ModelReply(content="Choose the configuration with 9999 requests per second."),
    ]), mcp_url)
    assert numeric.explanation is None
    assert "9999" not in numeric.answer

    clarification = run(ScriptedProvider([ModelReply(content="Which model should I analyse?")]), mcp_url)
    assert clarification.evidence == [] and clarification.explanation == clarification.answer


def test_catalog_group_summary_matches_known_profile_counts(mcp_url):
    result = run(ScriptedProvider([
        ModelReply(tool_calls=[call("get_catalog", {})]),
        ModelReply(content="There are 17 workload profiles."),
    ]), mcp_url, question="How many runs does each workload profile have?")
    catalog = result.evidence[0]
    assert catalog["tool_name"] == "get_catalog"
    coverage = {row["profile"]: (row["raw_runs"], row["validated_runs"]) for row in catalog["rows"]}
    assert len(coverage) == 17
    assert coverage["chat-medium"] == (377, 335)
    assert coverage["swebench-multiturn-short"] == (68, 0)
    assert sum(raw for raw, _ in coverage.values()) == catalog["metadata"]["total_runs"] == 2932
    assert sum(valid for _, valid in coverage.values()) == catalog["metadata"]["validated_runs"] == 2060
    assert "- chat-medium: 377 / 335" in result.answer
    # 17 is a count the catalog evidence supports, so the explanation is preserved.
    assert result.explanation == "There are 17 workload profiles."


class ApiProvider:
    """Test provider for the HTTP layer with the production close contract."""
    mode = "scripted"

    def __init__(self, replies):
        self.inner = ScriptedProvider(replies)

    async def complete(self, messages, tools, *, timeout):
        return await self.inner.complete(messages, tools, timeout=timeout)

    async def close(self):
        pass


def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def test_rejected_first_requests_do_not_consume_session_capacity(mcp_url, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    async def check():
        store = SessionStore(max_sessions=1)
        app = create_app(provider_mode="scripted", mcp_url=mcp_url, store=store)
        async with client_for(app) as client:
            for _ in range(3):
                response = await client.post("/api/chat", json={"question": "Revise", "scenario": "revise_ttft"})
                assert response.status_code == 409
            assert store.records == {}
            ok = await client.post("/api/chat", json={"question": "Catalog", "scenario": "catalog"})
            assert ok.status_code == 200

        groq_store = SessionStore(max_sessions=1)
        groq = create_app(provider_mode="groq", mcp_url=mcp_url, store=groq_store)
        async with client_for(groq) as client:
            assert (await client.get("/api/ready")).status_code == 503
            response = await client.post("/api/chat", json={"question": "Which models?"})
            assert response.status_code == 503 and "GROQ_API_KEY" not in response.text
            assert groq_store.records == {}
    asyncio.run(check())


def test_browser_evidence_is_allow_listed_and_reports_committed_state(mcp_url):
    async def check():
        app = create_app(provider_mode="scripted", mcp_url=mcp_url)
        async with client_for(app) as client:
            first = (await client.post("/api/chat", json={
                "question": "Recommend", "scenario": "cheapest_single_gpu"})).json()
            evidence = first["evidence"][0]
            row = evidence["rows"][0]
            assert row["run_id"] == "89d871970999"
            assert {"p99_ttft_ms", "hourly_usd", "price_source", "quality_warnings"} <= set(row)
            assert not {"zero_tpot_metric", "partial_completion_inferred", "inferred_completion_fraction",
                        "approximate_weight_memory_exceeds_vram"} & set(row)
            assert "source_file" not in evidence["metadata"]
            assert not {"hourly_prices_usd", "run_hourly_prices_usd"} & set(evidence["applied_constraints"])
            assert first["active_analysis"]["selection"][0]["run_id"] == "89d871970999"
            assert first["active_analysis"]["constraints"]["max_p99_ttft_ms"] == 200
            assert first["explanation"].startswith("The shortlist uses measured benchmark data")

            cost = (await client.post("/api/chat", json={
                "question": "Cost", "scenario": "cost", "session_id": first["session_id"]})).json()
            cost_row = cost["evidence"][0]["rows"][0]
            assert cost_row["operating_hours_per_month"] == 730 and cost_row["utilization"] == 1
            assert cost_row["monthly_usd"] == pytest.approx(cost_row["hourly_usd"] * 730)

            catalog = (await client.post("/api/chat", json={
                "question": "Coverage", "scenario": "catalog", "session_id": first["session_id"]})).json()
            assert catalog["evidence"][0]["catalog"]["model"][1] == "Llama-3.1-8B"
            assert set(catalog["evidence"][0]["rows"][0]) == {"profile", "raw_runs", "validated_runs"}
            # A catalog turn does not alter the committed recommendation.
            assert catalog["active_analysis"] == first["active_analysis"]
    asyncio.run(check())


def test_partial_failure_keeps_the_previous_committed_selection(mcp_url, monkeypatch):
    replies = [
        [ModelReply(tool_calls=[call("recommend_deployment", {
            "operation": "new", "model": "Llama-3.1-8B", "profile": "chat-medium", "limit": 1})]),
         ModelReply(content="Measured shortlist.")],
        [ModelReply(tool_calls=[call("recommend_deployment", {"operation": "revise", "max_p99_ttft_ms": 100}, "r")]),
         ModelReply(content="I could not complete the revision.")],
    ]
    monkeypatch.setattr(chat_api, "make_provider", lambda *args: ApiProvider(replies.pop(0)))
    original = MCPGateway.call

    async def failing(self, name, arguments, trusted_overrides=None, active_constraints=None):
        if arguments.get("operation") == "revise":
            raise RuntimeError("analytics unavailable")
        return await original(self, name, arguments, trusted_overrides, active_constraints)

    monkeypatch.setattr(MCPGateway, "call", failing)

    async def check():
        app = create_app(provider_mode="scripted", mcp_url=mcp_url)
        async with client_for(app) as client:
            first = (await client.post("/api/chat", json={"question": "Recommend"})).json()
            second = (await client.post("/api/chat", json={
                "question": "Tighten TTFT", "session_id": first["session_id"]})).json()
            assert second["status"] == "partial_failure"
            assert second["tool_executions"][0]["error_category"] == "mcp_execution"
            assert second["active_analysis"] == first["active_analysis"]
    asyncio.run(check())


def test_info_and_compiled_frontend_are_served(mcp_url, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Infera</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('infera')")

    async def check():
        app = create_app(provider_mode="scripted", mcp_url=mcp_url, frontend_dir=tmp_path)
        async with client_for(app) as client:
            info = (await client.get("/api/info")).json()
            assert info["provider"] == {"mode": "scripted", "label": "Scripted demo", "model": None,
                                        "configured": True, "natural_language": False,
                                        "primary_configured": True, "fallback": None}
            assert [item["name"] for item in info["scenarios"]] == [
                "cheapest_single_gpu", "revise_ttft", "cost", "summary", "catalog"]
            assert info["dataset"]["total_runs"] == 2932 and info["dataset"]["profiles"] == 17
            page = await client.get("/")
            assert page.status_code == 200 and "<title>Infera</title>" in page.text
            assert (await client.get("/assets/app.js")).status_code == 200
            assert (await client.get("/api/health")).json()["provider_mode"] == "scripted"
    asyncio.run(check())


def test_model_facing_schemas_drop_titles_but_keep_fields(mcp_url):
    async def check():
        async with MCPGateway(mcp_url) as gateway:
            for definition in gateway.tools.values():
                encoded = json.dumps(definition.provider_schema)
                assert '"title":' not in encoded
            # Validation still uses the untouched MCP schema.
            assert '"title":' in json.dumps(gateway.tools["recommend_deployment"].mcp_schema)
            schema = gateway.tools["recommend_deployment"].provider_schema
            assert {"model", "profile", "max_p99_ttft_ms", "operation"} <= set(schema["properties"])
            assert "per workload profile" in gateway.tools["get_catalog"].description
    asyncio.run(check())


def test_single_empty_completion_is_retried_once(mcp_url):
    result = run(ScriptedProvider([
        ModelReply(content="", finish_reason="stop"),
        ModelReply(content="Which workload profile should I analyse?", finish_reason="stop"),
    ]), mcp_url)
    assert result.status == "success"
    assert [e["category"] for e in result.events].count("empty_completion_retry") == 1


def test_follow_up_may_restate_applied_limits_but_not_invent_measurements():
    from infera.grounding import unsupported_claims
    observations = [{"tool_name": "recommend_deployment", "arguments": {"request": {
        "model": "Llama-3.1-8B", "profile": "chat-medium", "min_request_throughput": 5, "max_p99_ttft_ms": 150}},
        "result": {"status": "success", "data": [{
            "run_id": "23f0b13a6567", "request_throughput": 10.45, "p99_ttft_ms": 120.25,
            "constraint_margins": {"request_throughput_above_min": 5.45, "p99_ttft_ms_below_max": 29.75}}]}}]
    question = "Tighten the TTFT limit to 150 ms and keep everything else."
    restated = ("Run 23f0b13a6567 keeps at least 5 rps and P99 TTFT 120 ms, "
                "29.75 ms under the TTFT limit (previously 200 ms).")
    assert unsupported_claims(restated, question, observations, {"max_p99_ttft_ms": 200}) == []
    invented = "Run 23f0b13a6567 reaches 40 rps with P99 TTFT 95 ms."
    assert set(unsupported_claims(invented, question, observations)) == {
        "Unsupported rps measurement claim", "Unsupported ms measurement claim"}
    # A committed limit is accepted only beside constraint wording, not as a measurement.
    assert unsupported_claims("P99 TTFT was 200 ms.", question, observations, {"max_p99_ttft_ms": 200})


def test_failure_types_unwrap_exception_groups():
    from infera.agent import failure_types

    class Status(Exception):
        status_code = 400

    assert failure_types(ExceptionGroup("x", [Status(), ValueError()])) == "Status(400)/ValueError"


def test_explanation_keeps_caveats_with_identifiers_but_drops_numeric_and_ranking_sentences():
    from infera.evidence import safe_explanation
    text = ("P95 TTFT is not recorded for Llama-3.1-8B on H100; the dataset only has P99 metrics.\n"
            "The fastest option is run 23f0b13a6567 at 120 ms.\n"
            "| Hardware | P99 TTFT |\n| H100 | 120 ms |\n"
            "1. Validate under your own traffic before committing.")
    kept = safe_explanation("authoritative", text)
    assert kept == ("P95 TTFT is not recorded for Llama-3.1-8B on H100; the dataset only has P99 metrics.\n"
                    "1. Validate under your own traffic before committing.")
    assert safe_explanation("authoritative", "Llama-4-Scout is not in the catalog. It costs $4.89/hour.") == \
        "Llama-4-Scout is not in the catalog."
    assert safe_explanation("authoritative", "Pick the cheapest at 5 rps.") is None
    assert safe_explanation("", "Which model? 1. Llama-3.1-8B") == "Which model? 1. Llama-3.1-8B"


def test_unreachable_provider_is_a_distinct_status_without_state_change(mcp_url):
    from infera.openai_compatible import ProviderUnreachable

    def handler(request):
        raise httpx.ConnectTimeout("slow network", request=request)

    with pytest.raises(ProviderUnreachable):
        complete(groq_with(handler))

    session = AgentSession()
    result = run(ScriptedProvider([ProviderUnreachable("APITimeoutError")]), mcp_url, session=session)
    assert result.status == "provider_unreachable" and session.active_constraints is None
    assert any(e.get("error_category") == "provider_unreachable" for e in result.events)


def test_explanation_handles_unicode_hyphens_and_drops_code_blocks():
    from infera.evidence import safe_explanation
    text = ("Llama‑4‑Scout is not in the catalog; available models include Llama‑3.1‑70B.\n"
            "```\n{\"status\": \"infeasible\",\n \"data\": []}\n```\n"
            "Relax a constraint to see candidates.")
    assert safe_explanation("authoritative", text) == (
        "Llama‑4‑Scout is not in the catalog; available models include Llama‑3.1‑70B.\n"
        "Relax a constraint to see candidates.")
