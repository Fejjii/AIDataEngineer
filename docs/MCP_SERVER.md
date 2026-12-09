# Read-only MCP server

Data Pilot AI ships a small [Model Context Protocol](https://modelcontextprotocol.io) server so
Claude Code, Codex or any MCP client can inspect runs and check SQL. It is read-only.

## Tools

| Tool | Input | What it does |
|---|---|---|
| `list_runs` | `limit` (1 to 50, default 20) | Most recent operator console runs: status, timestamps, verifier and benchmark verdicts. |
| `get_run_scorecard` | `run_id` (UUID) | Benchmark verdict, workflow outcome, determinism, evidence completeness, metrics and per-workflow verifier verdicts. Row previews and SQL bodies are not returned. |
| `generate_select` | `question` (1 to 500 chars) | Generates one SELECT with `generate_sql_query`, then validates it like `validate_select`. |
| `validate_select` | `sql` (up to 8000 chars) | `classify_sql` must report one read-only `SELECT`; every table must be `DATABASE.SCHEMA.TABLE` inside the `snowflake_ro` allow-list (`AIDE_DEV`, `RAW`, `VANTARA_RAW`); only then is it `EXPLAIN`ed. |

What it does not do:
- It never executes SQL. `EXPLAIN` runs on the in-memory synthetic warehouse fake (DuckDB),
  not on a live Snowflake account.
- It has no write tool. It does not start runs, approve anything, or dispatch through
  `GovernedToolGateway.execute`, which records dispatch intents and audit events.
- Writes, DDL, multiple statements, `SHOW`/`DESCRIBE`, dynamic SQL and out-of-scope tables are
  refused before `EXPLAIN`. The refusal reason is in the result.
- Run history is read through a PostgreSQL connection opened with
  `default_transaction_read_only=on`, inside `SET TRANSACTION READ ONLY`. A write fails inside
  PostgreSQL.
- No live LLM is configured. `generate_select` returns a recorded replay statement: it is the
  same for every question and does not read the question. Each result says this in
  `llm_mode` (`recorded_replay`) and `llm_label`.

## Running it

From a checkout with dependencies installed (`uv sync --all-extras --dev`):

```bash
# stdio (what Claude Code and Codex launch)
uv run python -m aide.cli.mcp

# Streamable HTTP on http://127.0.0.1:8765/mcp (loopback only)
uv run python -m aide.cli.mcp --http --port 8765
```

`AIDE_DATABASE_URL` points the run tools at the control-plane database, for example the local
Docker PostgreSQL. Without it, `generate_select` and `validate_select` still work and the run
tools return an error that says run history is unavailable. Use a local or development
database; do not point it at production.

The HTTP transport binds to `127.0.0.1`, `localhost` or `::1` only and refuses any other
host. It answers `POST /mcp` with JSON (no server push, no sessions), returns 405 for
`GET`/`DELETE`, and rejects requests whose `Origin` is not a loopback host.

## Claude Code

stdio, for the current project only:

```bash
claude mcp add datapilot \
  -e AIDE_DATABASE_URL=postgresql+psycopg://postgres:<password>@127.0.0.1:5433/aide \
  -- uv run --directory /path/to/AIDataEngineer python -m aide.cli.mcp
```

Or share it with the repository in `.mcp.json` (keep the password out of the file; Claude Code
expands `${VAR}` from your environment):

```json
{
  "mcpServers": {
    "datapilot": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/AIDataEngineer", "python", "-m", "aide.cli.mcp"],
      "env": {"AIDE_DATABASE_URL": "${AIDE_DATABASE_URL}"}
    }
  }
}
```

HTTP, with the server already running:

```bash
claude mcp add --transport http datapilot http://127.0.0.1:8765/mcp
```

Check it with `claude mcp list`, or `/mcp` inside a session.

## Codex

stdio, in `~/.codex/config.toml`:

```toml
[mcp_servers.datapilot]
command = "uv"
args = ["run", "--directory", "/path/to/AIDataEngineer", "python", "-m", "aide.cli.mcp"]
env = { AIDE_DATABASE_URL = "postgresql+psycopg://postgres:<password>@127.0.0.1:5433/aide" }
```

or the same from the command line:

```bash
codex mcp add datapilot \
  --env AIDE_DATABASE_URL=postgresql+psycopg://postgres:<password>@127.0.0.1:5433/aide \
  -- uv run --directory /path/to/AIDataEngineer python -m aide.cli.mcp
```

HTTP, with the server already running:

```toml
[mcp_servers.datapilot]
url = "http://127.0.0.1:8765/mcp"
```

Check it with `codex mcp list`, or `/mcp` inside a session.

## Example

```text
> validate_select {"sql": "DELETE FROM RAW.SALES.ORDERS"}
REFUSED: The SQL is not read-only. Only a single SELECT is allowed.

> generate_select {"question": "Total order amount per customer"}
ACCEPTED
SELECT c.CUSTOMER_ID, c.CUSTOMER_NAME, SUM(o.AMOUNT) AS ORDER_AMOUNT FROM RAW.SALES.ORDERS o ...
No live LLM is configured. The SQL is a recorded replay response: it is the same for every
question and does not read the question text.
```

Code: `src/aide/cli/mcp/` (protocol and transports), `src/aide/app/text2sql.py` (SQL checks),
`src/aide/app/console/runs.py` (read-only run reader). Tests:
`tests/unit/cli/test_mcp_server.py`, `tests/unit/app/test_text2sql.py`,
`tests/integration/test_mcp_server_runs.py`.
