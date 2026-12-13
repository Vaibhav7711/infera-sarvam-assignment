"""Protocol tests against a real Streamable HTTP server process."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time

import pytest
from jsonschema import Draft202012Validator
from mcp.client import Client


@pytest.fixture(scope="module")
def mcp_url(tmp_path_factory):
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    env = os.environ.copy()
    env.pop("SARVAM_API_KEY", None)
    env["INFERA_DB_PATH"] = str(tmp_path_factory.mktemp("mcp") / "benchmarks.duckdb")
    env["INFERA_MCP_HOST"] = "127.0.0.1"
    env["INFERA_MCP_PORT"] = str(port)
    process = subprocess.Popen(
        [sys.executable, "-m", "infera.mcp_server"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError(f"MCP server exited: {process.stderr.read()}")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("MCP server did not start within 20 seconds")
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        process.stderr.close()


def test_streamable_http_discovery_and_sequential_calls(mcp_url):
    async def check():
        async with Client(mcp_url) as client:
            assert client.protocol_version
            assert client.server_capabilities.tools is not None
            discovered = (await client.list_tools()).tools
            by_name = {tool.name: tool for tool in discovered}
            assert set(by_name) == {
                "get_catalog", "query_benchmarks", "recommend_deployment",
                "estimate_deployment_cost", "summarize_benchmarks",
            }
            for tool in discovered:
                Draft202012Validator.check_schema(tool.input_schema)
                assert tool.annotations.read_only_hint is True
                assert tool.description
                assert tool.input_schema["additionalProperties"] is False
                assert len(json.dumps(tool.input_schema)) < 5000
                definitions = tool.input_schema.get("$defs", {})
                stack = [tool.input_schema]
                while stack:
                    item = stack.pop()
                    if isinstance(item, dict):
                        if "$ref" in item:
                            assert item["$ref"].startswith("#/$defs/")
                            assert item["$ref"].removeprefix("#/$defs/") in definitions
                        stack.extend(item.values())
                    elif isinstance(item, list):
                        stack.extend(item)
            assert by_name["get_catalog"].input_schema.get("required", []) == []
            for name in ("query_benchmarks", "recommend_deployment", "estimate_deployment_cost",
                         "summarize_benchmarks"):
                assert by_name[name].input_schema["required"] == ["request"]
            recommendation_schema = by_name["recommend_deployment"].input_schema
            assert recommendation_schema["$defs"]["RecommendationRequest"]["required"] == [
                "model", "profile"
            ]
            assert "milliseconds" in recommendation_schema["$defs"]["RecommendationRequest"]["properties"]["max_p99_ttft_ms"]["description"]

            catalog = await client.call_tool("get_catalog", {"model": "Llama-3.1-8B"})
            assert not catalog.is_error
            assert catalog.structured_content["status"] == "success"
            coverage = next(
                row for row in catalog.structured_content["data"]["profile_coverage"]
                if row["profile"] == "osworld-multiturn-short"
            )
            assert coverage["raw_runs"] == 32
            assert coverage["validated_runs"] == 0

            looked_up = await client.call_tool(
                "query_benchmarks",
                {"request": {
                    "model": "Llama-3.1-8B", "profile": "chat-medium",
                    "hardware": "H100x2", "engine": "vllm", "concurrency": 1,
                }},
            )
            assert looked_up.structured_content["data"][0]["run_id"] == "f6c530ee5005"
            assert looked_up.structured_content["metadata"]["quality_mode"] == "validated"

            recommended = await client.call_tool(
                "recommend_deployment",
                {"request": {
                    "model": "Llama-3.1-8B", "profile": "chat-medium",
                    "concurrency": 1, "max_gpu_count": 2,
                    "max_p99_e2el_ms": 3000, "limit": 1,
                }},
            )
            assert recommended.structured_content["status"] == "success"
            assert recommended.structured_content["data"][0]["run_id"] == "f6c530ee5005"
            assert recommended.structured_content["metadata"]["returned_records"] == 1

            cost = await client.call_tool(
                "estimate_deployment_cost",
                {"request": {"run_id": "f6c530ee5005", "hourly_usd": 7.5}},
            )
            assert cost.structured_content["status"] == "success"
            assert cost.structured_content["data"]["monthly_usd"] == 7.5 * 730
            assert cost.structured_content["data"]["price_source"] == "user supplied"

            invalid = await client.call_tool(
                "recommend_deployment",
                {"request": {
                    "model": "Llama-3.1-8B", "profile": "chat-medium",
                    "allowed_hardware": ["H1000"],
                }},
            )
            assert not invalid.is_error
            assert invalid.structured_content["status"] == "invalid_input"

            misplaced = await client.call_tool(
                "recommend_deployment",
                {
                    "request": {
                        "model": "Llama-3.1-8B", "profile": "chat-medium",
                        "objective": "min_hourly_cost", "min_request_throughput": 5,
                        "max_p99_ttft_ms": 200, "limit": 1,
                    },
                    "allowed_hardware": ["H100"],
                },
            )
            assert misplaced.is_error
            assert "allowed_hardware" in misplaced.content[0].text
            assert misplaced.structured_content is None

            nested_extra = await client.call_tool(
                "recommend_deployment",
                {"request": {
                    "model": "Llama-3.1-8B", "profile": "chat-medium",
                    "unexpected_constraint": 1,
                }},
            )
            assert nested_extra.is_error

            insufficient = await client.call_tool(
                "recommend_deployment",
                {"request": {
                    "model": "Llama-3.1-8B", "profile": "osworld-multiturn-short",
                }},
            )
            assert insufficient.structured_content["status"] == "insufficient_evidence"

            infeasible = await client.call_tool(
                "recommend_deployment",
                {"request": {
                    "model": "Llama-3.1-8B", "profile": "chat-medium",
                    "min_request_throughput": 1000,
                }},
            )
            assert infeasible.structured_content["status"] == "infeasible"

            malformed = await client.call_tool("query_benchmarks", {"request": {"limit": 999}})
            assert malformed.is_error
            unknown = await client.call_tool("no_such_tool", {})
            assert unknown.is_error

            again = await client.call_tool("get_catalog", {})
            assert again.structured_content["metadata"]["total_runs"] == 2932

        # The SDK also supports the classic initialize/capability handshake.
        async with Client(mcp_url, mode="legacy") as legacy_client:
            assert legacy_client.protocol_version
            assert legacy_client.server_capabilities.tools is not None
            assert len((await legacy_client.list_tools()).tools) == 5

    asyncio.run(check())


def test_smoke_client_exits_nonzero_on_tool_error(mcp_url):
    process = subprocess.run(
        [sys.executable, "-m", "infera.mcp_smoke", "--url", mcp_url,
         "--tool", "query_benchmarks", "--args", '{"request":{"limit":999}}'],
        capture_output=True, text=True, timeout=20,
    )
    assert process.returncode != 0
    assert "query_benchmarks failed" in process.stderr
    assert "limit" in process.stderr
