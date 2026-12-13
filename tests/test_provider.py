import asyncio
import json

import httpx

from infera.sarvam_provider import SarvamProvider


def test_openai_compatible_request_and_tool_response():
    seen = []

    def handler(request):
        seen.append((request, json.loads(request.content)))
        return httpx.Response(200, json={
            "id": "chat_1", "object": "chat.completion", "created": 1,
            "model": "deepseekv4.1-flash-1017",
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None,
                "tool_calls": [{"id": "call_1", "type": "function", "function": {
                    "name": "get_catalog", "arguments": "{}"}}],
            }}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        })

    async def check():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        provider = SarvamProvider("test-key", http_client=client)
        try:
            reply = await provider.complete(
                [{"role": "user", "content": "Which models?"}],
                [{"type": "function", "function": {"name": "get_catalog", "description": "Catalog",
                    "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}],
                timeout=5,
            )
            assert reply.tool_calls[0].id == "call_1"
            assert reply.usage["total_tokens"] == 15
        finally:
            await provider.close()

    asyncio.run(check())
    request, body = seen[0]
    assert request.url.path == "/v2/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    assert body["model"] == "deepseekv4.1-flash-1017"
    assert body["tool_choice"] == "auto"
    assert body["tools"][0]["function"]["name"] == "get_catalog"


def test_finish_reason_and_empty_response_are_preserved():
    responses = [
        {"choices": [{"index": 0, "finish_reason": "length", "message": {
            "role": "assistant", "content": "The winner is"}}]},
        {"choices": [{"index": 0, "finish_reason": "stop", "message": {
            "role": "assistant", "content": ""}}]},
        {"choices": []},
    ]

    def handler(request):
        payload = responses.pop(0)
        return httpx.Response(200, json={"id": "chat_2", "object": "chat.completion",
                                         "created": 1, "model": "deepseekv4.1-flash-1017", **payload})

    async def check():
        provider = SarvamProvider("test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        try:
            replies = [await provider.complete([{"role": "user", "content": "test"}], [], timeout=5)
                       for _ in range(3)]
            assert replies[0].finish_reason == "length"
            assert replies[0].content == "The winner is"
            assert replies[1].finish_reason == "stop"
            assert replies[1].content == ""
            assert replies[2].finish_reason == "empty"
        finally:
            await provider.close()

    asyncio.run(check())


def test_transient_provider_retry_stays_inside_one_timeout():
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error": {"message": "temporary", "type": "server_error"}})
        return httpx.Response(200, json={
            "id": "chat_ok", "object": "chat.completion", "created": 1,
            "model": "deepseekv4.1-flash-1017",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": "Ready"}}],
        })

    async def check():
        provider = SarvamProvider("test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        try:
            reply = await provider.complete([{"role": "user", "content": "test"}], [], timeout=1)
            assert reply.content == "Ready"
        finally:
            await provider.close()

    asyncio.run(check())
    assert calls == 2


def test_provider_deadline_covers_retries():
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.2)
        return httpx.Response(503, json={"error": {"message": "temporary", "type": "server_error"}})

    async def check():
        provider = SarvamProvider("test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        try:
            try:
                await provider.complete([{"role": "user", "content": "test"}], [], timeout=0.05)
            except TimeoutError:
                pass
            else:
                raise AssertionError("Expected provider deadline")
        finally:
            await provider.close()

    asyncio.run(check())
    assert calls == 1
