"""Sarvam-first failover to Groq within a turn (mocked providers, no credits)."""

import asyncio

import httpx
import pytest

from infera.agent import AgentSession
from infera.failover import FailoverProvider
from infera.openai_compatible import ProviderRateLimited, ProviderUnreachable
from infera.provider import ModelReply
from infera.providers import make_provider, provider_configured
from infera.sarvam_provider import SarvamProvider
from test_agent import ScriptedProvider, call, run
from test_mcp_protocol import mcp_url


class Fake(ScriptedProvider):
    def __init__(self, mode, replies):
        super().__init__(replies)
        self.mode = mode

    async def close(self):
        pass


def sarvam_returning(status, body):
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body)))
    return SarvamProvider("test-key", http_client=client)


def complete(provider, timeout=5):
    return asyncio.run(provider.complete([{"role": "user", "content": "hi"}], [], timeout=timeout))


def test_primary_success_never_touches_the_backup():
    backup = Fake("groq", [])
    provider = FailoverProvider(Fake("sarvam", [ModelReply(content="ok")]), backup)
    assert complete(provider).content == "ok"
    assert provider.mode == "sarvam" and provider.fallback is None and backup.requests == []


@pytest.mark.parametrize("status,body,reason", [
    (401, {"error": {"message": "bad key"}}, "authentication"),
    (402, {"error": {"message": "No credits available.", "code": "insufficient_quota_error"}}, "quota_exhausted"),
    (429, {"error": {"message": "slow down"}}, "rate_limited"),
    (503, {"error": {"message": "down"}}, "server_error"),
])
def test_provider_failures_fall_back_to_groq(status, body, reason):
    provider = FailoverProvider(sarvam_returning(status, body), Fake("groq", [ModelReply(content="from groq")]))
    assert complete(provider).content == "from groq"
    assert provider.mode == "groq"
    assert provider.fallback == {"from": "sarvam", "to": "groq", "reason": reason}


def test_request_errors_never_fall_back():
    backup = Fake("groq", [ModelReply(content="unused")])
    provider = FailoverProvider(sarvam_returning(400, {"error": {"message": "bad request"}}), backup)
    with pytest.raises(Exception) as raised:
        complete(provider)
    assert type(raised.value).__name__ == "BadRequestError"
    assert backup.requests == [] and provider.fallback is None


def test_primary_timeout_reserves_time_for_the_backup():
    class Slow(Fake):
        async def complete(self, messages, tools, *, timeout):
            await asyncio.sleep(10)

    provider = FailoverProvider(Slow("sarvam", []), Fake("groq", [ModelReply(content="fast")]))
    assert complete(provider, timeout=2).content == "fast"
    assert provider.fallback["reason"] == "timeout"


def test_mid_turn_failover_keeps_tool_results_and_does_not_replay(mcp_url):
    primary = Fake("sarvam", [
        ModelReply(tool_calls=[call("get_catalog", {})]),
        ProviderUnreachable("APITimeoutError"),
    ])
    backup = Fake("groq", [ModelReply(content="Here is the dataset coverage.")])
    result = run(FailoverProvider(primary, backup), mcp_url, question="What does the dataset cover?")
    assert result.status == "success" and result.provider_mode == "groq"
    assert result.fallback == {"from": "sarvam", "to": "groq", "reason": "unreachable"}
    assert [event["tool_name"] for event in result.events if event["category"] == "tool"] == ["get_catalog"]
    # Groq continued from the same messages, including the completed tool result.
    assert any(message["role"] == "tool" for message in backup.requests[0][0])


def test_both_failing_is_recoverable_and_next_turn_tries_sarvam_first(mcp_url):
    session = AgentSession()
    failed = run(FailoverProvider(Fake("sarvam", [ProviderUnreachable("x")]),
                                  Fake("groq", [ProviderRateLimited(15)])), mcp_url, session=session)
    assert failed.status == "rate_limited" and session.active_constraints is None
    recovered = run(FailoverProvider(Fake("sarvam", [ModelReply(content="Which model should I analyse?")]),
                                     Fake("groq", [])), mcp_url, session=session)
    assert recovered.status == "success" and recovered.provider_mode == "sarvam" and recovered.fallback is None


def test_configuration_never_enters_scripted_mode(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert not provider_configured("sarvam")
    with pytest.raises(ValueError):
        make_provider("sarvam", "catalog")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    provider = make_provider("sarvam", "catalog")
    assert isinstance(provider, FailoverProvider) and provider.mode == "groq"
    assert provider.fallback["reason"] == "missing_credentials"
    monkeypatch.setenv("INFERA_FALLBACK", "none")
    assert not provider_configured("sarvam")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-key")
    assert isinstance(make_provider("sarvam", "catalog"), SarvamProvider)
