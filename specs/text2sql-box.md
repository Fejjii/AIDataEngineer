# Spec: plain-English Text2SQL question box (Week 1 upgrade b)

## Problem

An operator can only run the one fixed scenario. There is no way to ask a data question in
plain English and see the SQL the platform would write and whether its own gates accept it.

## Scope of this change

- `src/aide/app/text2sql.py` (shared with `feat/mcp-server`, same commit `4415796`):
  `Text2SqlService.ask(question)` runs `interpret_requirement` and `generate_sql_query`, then
  `classify_sql` must report one read-only SELECT, every table must be fully qualified and
  inside the `snowflake_ro` allow-list, and only then does the read-only fake warehouse run
  `EXPLAIN`. Refused SQL never reaches `EXPLAIN`. Nothing is executed or written.
- Console: `GET /console/ask` (form) and `POST /console/ask` (CSRF-protected form). The page
  shows the question, the generated SQL, the classification, the tables read, the scope
  check and the EXPLAIN result, plus an "Ask" link in the top navigation.
- API: `POST /v1/text2sql` with `{"question": "..."}`, an operator session cookie and the
  `X-CSRF-Token` header. It returns the same result as JSON. Extra fields (for example `sql`)
  are rejected with 422: the box takes a question only, never client SQL.
- `aide.api` reaches the service through a `Text2SqlPort` protocol in `console_ports.py`;
  `asgi.py` wires `Text2SqlService`. Without a port the routes return 503 and say the box is
  not configured.
- Honest labels: no live LLM is wired in (`aide.llm.gateway.LlmGateway` replays recorded
  responses). The page and the JSON say "No live LLM is configured. The SQL is a recorded
  replay response: it is the same for every question and does not read the question text."
  EXPLAIN is labelled as running on the in-memory synthetic warehouse fake, not Snowflake.

Out of scope: executing the SQL, a live LLM, live Snowflake, saving questions or history.

## Acceptance criteria

1. Without an operator session: `GET /console/ask` redirects to sign-in, `POST /console/ask`
   returns 401 and `POST /v1/text2sql` returns 401.
2. Signed in, the page shows the question form and the no-live-LLM label; the overview links
   to `/console/ask`.
3. Asking "Total order amount per customer" shows the SELECT, `data-accepted="true"`,
   read-only, in scope, EXPLAIN valid, the recorded-replay label and the synthetic EXPLAIN
   label, with the console CSP header.
4. A forged CSRF token returns 403. The question is HTML-escaped.
5. Empty and over-long (more than 500 characters) questions return 400 and no result.
6. `POST /v1/text2sql` returns the JSON result with `accepted`, `classification`, `scope`,
   `explain`, `llm_mode: recorded_replay` and the label; missing CSRF is 403; a body with
   `sql` is 422; a blank question is 400.
7. No rows are written to workflows, audit events, artifacts, gateway dispatch intents or
   console runs by any question.
8. Without a configured port the routes return 503 "not configured".
9. Existing operator console and HTTP auth tests stay green.

## Test plan

- `tests/unit/app/test_text2sql.py` (shared), `tests/integration/test_text2sql_box.py` (new).
- Full gates once at the end: `ruff check .`, `ruff format --check .`,
  `mypy src tests asgi.py`, `lint-imports`, `alembic upgrade head`, `alembic check`,
  `pytest -rs`.

## Merge order

Independent of the Phase 2 PRs (#50 to #54, #57 to #60). It touches `console_routes.py`,
`console_ports.py`, `app.py`, `asgi.py` and `base.html`; none of the Phase 2 PRs change those
files (checked with `git diff --name-only origin/main...<branch>` for each). PR #47 (console
wording, open) edits `home.html`, `run.html`, `_macros.html`, `present.py` and `snapshot.py`,
not `base.html`, so it does not overlap either. Commit `4415796` is shared byte-for-byte with `feat/mcp-server`; whichever PR
merges first carries it.
