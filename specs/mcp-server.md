# Spec: read-only MCP server (Week 1 upgrade a)

## Problem

Claude Code, Codex and other agents can only read Data Pilot AI's runs or check SQL through
the browser console or the database. There is no machine interface that is safe by
construction for an agent to call.

## Scope of this change

- `src/aide/cli/mcp/`: a Model Context Protocol server (JSON-RPC 2.0) with no new
  dependencies. Transports: stdio (`python -m aide.cli.mcp`) and optional Streamable HTTP
  (`--http`, `POST /mcp`, JSON responses only, loopback bind only, Origin check). It lives in
  the CLI layer because `aide.api` may not import persistence, connectors or the LLM gateway,
  even transitively, and `aide.api` and `aide.cli` may not import each other. `server.py`
  sees only ports (`RunReader`, `SqlChecker`); `main.py` wires the concrete services.
- Four tools, all annotated `readOnlyHint: true`, `destructiveHint: false`:
  `list_runs`, `get_run_scorecard`, `generate_select`, `validate_select`.
- `src/aide/app/console/runs.py`: `ReadOnlyRunReader` reads operator console runs and the
  scorecard fields of their stored snapshot inside `read_only_unit_of_work`
  (`SET TRANSACTION READ ONLY`). The MCP engine also sets
  `default_transaction_read_only=on` on every connection.
- `src/aide/app/text2sql.py` (shared with `feat/text2sql-box`, same commit `4415796`):
  `generate_sql_query` → `classify_sql` must report one read-only SELECT → every table fully
  qualified and inside the `snowflake_ro` allow-list → `EXPLAIN` on the synthetic warehouse
  fake. Refused SQL never reaches `EXPLAIN`.
- `docs/MCP_SERVER.md`: setup for Claude Code and Codex, stdio and HTTP.

"Over app/gateway.py": `GovernedToolGateway.execute` materialises a task claim and persists
dispatch intents, attempts and audit events, so every call through it is a database write.
A server with no writes cannot call it. The server reuses the same read-only building blocks
the gateway's generation phase uses (`generate_sql_query`, `classify_sql`, the connector
allow-list and `validate_query` EXPLAIN) and adds no SQL authority of its own.

Out of scope: executing SQL, starting runs, approvals, a live LLM, live Snowflake, auth for a
non-loopback HTTP deployment.

## Acceptance criteria

1. `initialize` returns a supported protocol version, only the `tools` capability, server
   name `datapilot-readonly` and instructions that say read-only.
2. `tools/list` returns exactly the four tools; each is read-only and rejects extra
   arguments.
3. `validate_select` refuses DELETE, UPDATE, INSERT, DROP, TRUNCATE, MERGE, CREATE (even
   though the fake warehouse would EXPLAIN a CREATE), ALTER, GRANT, multi-statement, SHOW and
   dynamic SQL, with a reason, and does not run EXPLAIN for them.
4. Out-of-scope and unqualified tables are refused; an in-scope SELECT with a bad column runs
   EXPLAIN and is reported invalid.
5. `generate_select` returns an accepted SELECT and labels it `recorded_replay` with
   "No live LLM is configured"; two different questions give the same SQL, and the label says
   so.
6. `list_runs` and `get_run_scorecard` read seeded runs from PostgreSQL; the scorecard leaves
   out row previews and SQL bodies; unknown and malformed run ids are tool errors; row counts
   in the control-plane tables are unchanged after the calls.
7. An INSERT through the MCP server's session factory fails with "read-only transaction".
8. stdio round trip through `python -m aide.cli.mcp` works; HTTP returns 202 for
   notifications, 403 for a foreign Origin, 405 for GET; non-loopback binds are refused.
9. Without `AIDE_DATABASE_URL` the run tools return a clear tool error and the SQL tools work.

## Test plan

- `tests/unit/app/test_text2sql.py`, `tests/unit/cli/test_mcp_server.py`,
  `tests/integration/test_mcp_server_runs.py` (new).
- Full gates once at the end: `ruff check .`, `ruff format --check .`,
  `mypy src tests asgi.py`, `lint-imports`, `alembic upgrade head`, `alembic check`,
  `pytest -rs`.

## Merge order

Independent of the Phase 2 PRs (#50 to #54, #57 to #60): it only adds files. Commit `4415796`
(`src/aide/app/text2sql.py` and its test) is shared byte-for-byte with `feat/text2sql-box`;
whichever PR merges first carries it and the other's diff shrinks.
