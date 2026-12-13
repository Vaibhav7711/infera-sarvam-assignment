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
