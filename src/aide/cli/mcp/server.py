"""Read-only Model Context Protocol server (JSON-RPC 2.0), transport independent.

Four tools, all read-only:

- ``list_runs`` and ``get_run_scorecard`` read persisted operator console runs
  through a ``SET TRANSACTION READ ONLY`` session.
- ``generate_select`` and ``validate_select`` call the Text2SQL service
  (``aide.app.text2sql``): classify, scope-check and EXPLAIN one SELECT. Nothing
  is executed.

There is no tool that writes, executes SQL, starts a run or dispatches through
``GovernedToolGateway``; that gateway persists dispatch intents and audit
events, so it is a write path by design.

This module only sees ports; ``aide.cli.mcp.main`` wires the concrete services.
"""

from __future__ import annotations

import json
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

SERVER_NAME = "datapilot-readonly"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
LATEST_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[-1]
INSTRUCTIONS = (
    "Data Pilot AI read-only server. Tools list operator console runs, read a run's "
    "scorecard, and generate or validate one read-only SELECT. Nothing is executed "
    "and nothing is written. No live LLM is configured: generate_select returns a "
    "recorded replay SQL statement and says so."
)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602


# Mirrors aide.app.text2sql; tests/unit/cli/test_mcp_server.py keeps them equal.
MAX_QUESTION_CHARS = 500
MAX_SQL_CHARS = 8000


class RunReader(Protocol):
    async def list_runs(self, *, limit: int = 20) -> list[dict[str, Any]]: ...

    async def scorecard(self, run_id: UUID) -> dict[str, Any] | None: ...


class SqlAnswer(Protocol):
    @property
    def sql(self) -> str: ...

    @property
    def accepted(self) -> bool: ...

    @property
    def refusal_reason(self) -> str | None: ...

    @property
    def llm_label(self) -> str: ...

    def model_dump(self, *, mode: str = "python") -> dict[str, Any]: ...


class SqlChecker(Protocol):
    async def ask(self, question: str) -> SqlAnswer: ...

    async def validate(self, sql: str) -> SqlAnswer: ...


class _ListRunsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=50)


class _ScorecardArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID


class _GenerateArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)


class _ValidateArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=MAX_SQL_CHARS)


_READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "list_runs",
        "title": "List operator console runs",
        "description": "Most recent operator console runs with status and verdicts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20}
            },
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY,
    },
    {
        "name": "get_run_scorecard",
        "title": "Get a run's scorecard",
        "description": (
            "Benchmark verdict, evidence completeness, determinism, metrics and per-workflow "
            "verifier verdicts for one run. Row previews and SQL bodies are not returned."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": {"type": "string", "format": "uuid"}},
            "required": ["run_id"],
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY,
    },
    {
        "name": "generate_select",
        "title": "Generate and validate a read-only SELECT",
        "description": (
            "Turn a plain-English question into one SELECT, then classify it, check it "
            "against the read-only allow-list and EXPLAIN it on the synthetic warehouse "
            "fake. The SQL is never executed. No live LLM is configured, so the SQL is a "
            "recorded replay response and is the same for every question."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "minLength": 1, "maxLength": MAX_QUESTION_CHARS}
            },
            "required": ["question"],
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY,
    },
    {
        "name": "validate_select",
        "title": "Validate a read-only SELECT",
        "description": (
            "Classify, scope-check and EXPLAIN caller-supplied SQL. Anything other than one "
            "read-only SELECT over allow-listed tables is refused before EXPLAIN. The SQL is "
            "never executed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"sql": {"type": "string", "minLength": 1, "maxLength": MAX_SQL_CHARS}},
            "required": ["sql"],
            "additionalProperties": False,
        },
        "annotations": _READ_ONLY,
    },
)
TOOL_NAMES: tuple[str, ...] = tuple(str(tool["name"]) for tool in TOOLS)


class _ToolError(Exception):
    pass


class McpServer:
    """Stateless JSON-RPC handler. Transports feed it one message at a time."""

    def __init__(
        self,
        *,
        runs: RunReader | None,
        sql: SqlChecker,
    ) -> None:
        self._runs = runs
        self._sql = sql

    async def handle_raw(self, raw: str) -> dict[str, Any] | None:
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return _error(None, PARSE_ERROR, "parse error")
        if not isinstance(message, dict):
            return _error(None, INVALID_REQUEST, "expected one JSON-RPC object")
        return await self.handle(message)

    async def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        ident = message.get("id")
        method = message.get("method")
        if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
            if "id" not in message:
                return None
            return _error(ident, INVALID_REQUEST, "invalid JSON-RPC request")
        if "id" not in message:
            return None  # notification, e.g. notifications/initialized
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return _error(ident, INVALID_PARAMS, "params must be an object")
        if method == "initialize":
            return _result(ident, _initialize(params))
        if method == "ping":
            return _result(ident, {})
        if method == "tools/list":
            return _result(ident, {"tools": list(TOOLS)})
        if method == "tools/call":
            name = params.get("name")
            if name not in TOOL_NAMES:
                return _error(ident, INVALID_PARAMS, f"unknown tool: {name}")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return _error(ident, INVALID_PARAMS, "arguments must be an object")
            return _result(ident, await self._call(str(name), arguments))
        return _error(ident, METHOD_NOT_FOUND, f"method not found: {method}")

    async def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "list_runs":
                limit = _ListRunsArgs.model_validate(arguments).limit
                runs = await self._reader().list_runs(limit=limit)
                return _tool_result(f"{len(runs)} run(s).", {"runs": runs})
            if name == "get_run_scorecard":
                run_id = _ScorecardArgs.model_validate(arguments).run_id
                card = await self._reader().scorecard(run_id)
                if card is None:
                    raise _ToolError(f"run {run_id} was not found")
                return _tool_result(f"Scorecard for run {run_id}.", card)
            if name == "generate_select":
                question = _GenerateArgs.model_validate(arguments).question
                return _sql_result(await self._sql.ask(question))
            sql = _ValidateArgs.model_validate(arguments).sql
            return _sql_result(await self._sql.validate(sql))
        except ValidationError as exc:
            return _tool_error(f"invalid arguments: {exc.error_count()} error(s)")
        except (_ToolError, ValueError) as exc:
            return _tool_error(str(exc))

    def _reader(self) -> RunReader:
        if self._runs is None:
            raise _ToolError("AIDE_DATABASE_URL is not set, so run history is unavailable.")
        return self._runs


def _initialize(params: dict[str, Any]) -> dict[str, Any]:
    requested = params.get("protocolVersion")
    version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        "instructions": INSTRUCTIONS,
    }


def _sql_result(result: SqlAnswer) -> dict[str, Any]:
    verdict = "ACCEPTED" if result.accepted else f"REFUSED: {result.refusal_reason}"
    summary = f"{verdict}\n\n{result.sql}\n\n{result.llm_label}"
    return _tool_result(summary, result.model_dump(mode="json"))


def _tool_result(summary: str, structured: dict[str, Any]) -> dict[str, Any]:
    payload = json.dumps(structured, sort_keys=True, default=str)
    return {
        "content": [{"type": "text", "text": f"{summary}\n\n{payload}"}],
        "structuredContent": structured,
        "isError": False,
    }


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _result(ident: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}
