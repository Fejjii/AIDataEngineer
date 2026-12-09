"""stdio and Streamable HTTP transports for the read-only MCP server."""

from __future__ import annotations

import asyncio
import json
from typing import Any, TextIO
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from aide.cli.mcp.server import INVALID_REQUEST, PARSE_ERROR, McpServer

MCP_PATH = "/mcp"
_MAX_BODY_BYTES = 64 * 1024
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


async def serve_stdio(server: McpServer, stdin: TextIO, stdout: TextIO) -> None:
    """Newline-delimited JSON-RPC. Only protocol messages are written to stdout."""
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, stdin.readline)
        if not line:
            return
        if not line.strip():
            continue
        response = await server.handle_raw(line)
        if response is not None:
            stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
            stdout.flush()


def create_mcp_http_app(server: McpServer) -> FastAPI:
    """Streamable HTTP with JSON responses only. No sessions and no server push."""
    app = FastAPI(title="Data Pilot AI read-only MCP", docs_url=None, redoc_url=None)

    @app.post(MCP_PATH)
    async def post(request: Request) -> Response:
        if not _origin_allowed(request.headers.get("origin")):
            return JSONResponse(_rpc_error(INVALID_REQUEST, "origin not allowed"), 403)
        raw = await request.body()
        if len(raw) > _MAX_BODY_BYTES:
            return JSONResponse(_rpc_error(INVALID_REQUEST, "request too large"), 413)
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return JSONResponse(_rpc_error(PARSE_ERROR, "parse error"), 400)
        if not isinstance(message, dict):
            return JSONResponse(_rpc_error(INVALID_REQUEST, "batches are not supported"), 400)
        response = await server.handle(message)
        if response is None:
            return Response(status_code=202)
        return JSONResponse(response)

    @app.get(MCP_PATH)
    async def get() -> Response:
        return Response(status_code=405, headers={"Allow": "POST"})

    @app.delete(MCP_PATH)
    async def delete() -> Response:
        return Response(status_code=405, headers={"Allow": "POST"})

    return app


def _origin_allowed(origin: str | None) -> bool:
    """Block DNS rebinding: browsers may only call from a loopback origin."""
    if origin is None:
        return True
    host = urlsplit(origin).hostname
    return host is not None and host in _LOOPBACK_HOSTS


def _rpc_error(code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}


def is_loopback(host: str) -> bool:
    return host in _LOOPBACK_HOSTS
