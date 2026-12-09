"""Read-only MCP server: protocol, tool surface, stdio and HTTP transports."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from aide.app import text2sql
from aide.app.text2sql import Text2SqlService
from aide.cli.mcp import TOOL_NAMES, McpServer, create_mcp_http_app
from aide.cli.mcp import server as mcp_server
from aide.cli.mcp.main import ensure_loopback

_REPO = Path(__file__).resolve().parents[3]


def _request(method: str, params: dict[str, Any] | None = None, ident: int = 1) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "id": ident, "method": method}
    if params is not None:
        message["params"] = params
    return message


async def _call(server: McpServer, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    response = await server.handle(_request("tools/call", {"name": name, "arguments": arguments}))
    assert response is not None
    assert "result" in response, response
    result: dict[str, Any] = response["result"]
    return result


@pytest.fixture
def server() -> McpServer:
    return McpServer(runs=None, sql=Text2SqlService())


def test_tool_limits_match_the_service() -> None:
    assert mcp_server.MAX_QUESTION_CHARS == text2sql.MAX_QUESTION_CHARS
    assert mcp_server.MAX_SQL_CHARS == text2sql.MAX_SQL_CHARS


@pytest.mark.asyncio
async def test_initialize_advertises_tools_only(server: McpServer) -> None:
    response = await server.handle(
        _request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        )
    )
    assert response is not None
    result = response["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert set(result["capabilities"]) == {"tools"}
    assert result["serverInfo"]["name"] == "datapilot-readonly"
    assert "read-only" in result["instructions"].lower()


@pytest.mark.asyncio
async def test_unknown_protocol_version_gets_the_latest_supported(server: McpServer) -> None:
    response = await server.handle(_request("initialize", {"protocolVersion": "1999-01-01"}))
    assert response is not None
    assert response["result"]["protocolVersion"] == "2025-06-18"


@pytest.mark.asyncio
async def test_tool_surface_is_exactly_four_read_only_tools(server: McpServer) -> None:
    response = await server.handle(_request("tools/list"))
    assert response is not None
    tools = response["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert (
        names
        == set(TOOL_NAMES)
        == {
            "list_runs",
            "get_run_scorecard",
            "generate_select",
            "validate_select",
        }
    )
    for tool in tools:
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["additionalProperties"] is False


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM RAW.SALES.ORDERS",
        "UPDATE RAW.SALES.ORDERS SET AMOUNT = 0",
        "INSERT INTO RAW.SALES.ORDERS VALUES (9, 9, '2026-01-01', 1)",
        "DROP TABLE RAW.SALES.ORDERS",
        "CREATE TABLE AIDE_DEV.PUBLIC.X AS SELECT 1 AS A",
        "SELECT 1; DELETE FROM RAW.SALES.ORDERS",
    ],
)
@pytest.mark.asyncio
async def test_validate_select_refuses_write_sql(server: McpServer, sql: str) -> None:
    result = await _call(server, "validate_select", {"sql": sql})

    structured = result["structuredContent"]
    assert structured["accepted"] is False
    assert structured["explain"]["ran"] is False
    assert structured["refusal_reason"]
    assert result["content"][0]["text"].startswith("REFUSED")


@pytest.mark.asyncio
async def test_generate_select_returns_validated_sql_and_honest_label(server: McpServer) -> None:
    result = await _call(server, "generate_select", {"question": "Order amount per customer"})

    structured = result["structuredContent"]
    assert result["isError"] is False
    assert structured["accepted"] is True
    assert structured["sql"].upper().startswith("SELECT")
    assert structured["classification"]["is_read_only"] is True
    assert structured["explain"]["valid"] is True
    assert structured["llm_mode"] == "recorded_replay"
    assert "No live LLM" in structured["llm_label"]


@pytest.mark.asyncio
async def test_run_tools_report_missing_database(server: McpServer) -> None:
    listed = await _call(server, "list_runs", {})
    scorecard = await _call(
        server, "get_run_scorecard", {"run_id": "11111111-1111-1111-1111-111111111111"}
    )
    for result in (listed, scorecard):
        assert result["isError"] is True
        assert "AIDE_DATABASE_URL" in result["content"][0]["text"]


@pytest.mark.asyncio
async def test_bad_arguments_are_tool_errors(server: McpServer) -> None:
    extra = await _call(server, "validate_select", {"sql": "SELECT 1", "execute": True})
    missing = await _call(server, "generate_select", {})
    empty = await _call(server, "generate_select", {"question": "  "})
    for result in (extra, missing, empty):
        assert result["isError"] is True


@pytest.mark.asyncio
async def test_protocol_errors(server: McpServer) -> None:
    unknown_tool = await server.handle(
        _request("tools/call", {"name": "execute_query", "arguments": {}})
    )
    unknown_method = await server.handle(_request("resources/write"))
    not_an_object = await server.handle_raw("[1, 2")
    notification = await server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    ping = await server.handle(_request("ping"))

    assert unknown_tool is not None and unknown_tool["error"]["code"] == -32602
    assert unknown_method is not None and unknown_method["error"]["code"] == -32601
    assert not_an_object is not None and not_an_object["error"]["code"] == -32700
    assert notification is None
    assert ping == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_stdio_transport_round_trip() -> None:
    lines = [
        _request("initialize", {"protocolVersion": "2025-06-18"}, 1),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        _request("tools/list", None, 2),
        _request(
            "tools/call",
            {"name": "validate_select", "arguments": {"sql": "DROP TABLE RAW.SALES.ORDERS"}},
            3,
        ),
    ]
    env = {key: value for key, value in os.environ.items() if not key.startswith("AIDE_")}
    completed = subprocess.run(
        [sys.executable, "-m", "aide.cli.mcp"],
        input="".join(json.dumps(item) + "\n" for item in lines),
        capture_output=True,
        text=True,
        cwd=_REPO,
        env=env,
        timeout=120,
        check=True,
    )
    responses = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]

    assert [item["id"] for item in responses] == [1, 2, 3]
    assert len(responses[1]["result"]["tools"]) == 4
    assert responses[2]["result"]["structuredContent"]["accepted"] is False


@pytest.mark.asyncio
async def test_http_transport(server: McpServer) -> None:
    app = create_mcp_http_app(server)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        init = await client.post(
            "/mcp",
            json=_request("initialize", {"protocolVersion": "2025-06-18"}),
            headers={"Accept": "application/json, text/event-stream"},
        )
        notified = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        refused = await client.post(
            "/mcp",
            json=_request(
                "tools/call",
                {
                    "name": "validate_select",
                    "arguments": {"sql": "TRUNCATE TABLE RAW.SALES.ORDERS"},
                },
            ),
        )
        foreign = await client.post(
            "/mcp", json=_request("ping"), headers={"Origin": "https://evil.example"}
        )
        stream = await client.get("/mcp")

    assert init.status_code == 200
    assert init.json()["result"]["serverInfo"]["name"] == "datapilot-readonly"
    assert notified.status_code == 202
    assert refused.json()["result"]["structuredContent"]["accepted"] is False
    assert foreign.status_code == 403
    assert stream.status_code == 405


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_http_binds_loopback(host: str) -> None:
    ensure_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com"])
def test_http_refuses_non_loopback(host: str) -> None:
    with pytest.raises(SystemExit):
        ensure_loopback(host)
