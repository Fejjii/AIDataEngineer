# Data Pilot AI: handoff (as of 9 Dec 2026)

Repo: Fejjii/AIDataEngineer (public, Python; personal Fejjii account). Owner: Sofien Fejji.
From now on, work runs in Claude Code or Codex, whichever has usage. This file is docs/HANDOFF.md (branch docs/handoff, draft PR #56). Update it at the end of every session so either tool can pick up. AGENTS.md and CLAUDE.md hold the same text and point here.

## Mission
Prove end to end whether Data Pilot AI achieves what its README claims, then fix, test and validate it, in three phases:
1. Audit (done)
2. Test-first fixes (in progress)
3. End-to-end validation

## Phase 1 audit: done
- Report: AUDIT_REPORT.md on branch audit/phase-1-report, draft PR #49. Head audited: 19435af.
- Verdict: PARTLY. 0 critical, 2 high, 9 medium, 9 low findings.
- High findings:
  - F-H1: duplicate invoice headers inflate revenue while every gate says PASS.
  - F-H2: the business request text is ignored.
- No live LLM is wired in; the "AI/agentic" wording overclaims (F-M9).

## Phase 2 fixes (from AUDIT_REPORT.md section 8)
Status on 9 Dec 2026: every PR below is a draft with all gates green at the head shown. Gates are ruff, ruff format --check, mypy strict (`mypy src tests asgi.py`), lint-imports (13 kept), alembic upgrade head plus alembic check, and `pytest -rs` on local PostgreSQL 16 in Docker. Nothing is merged. Baseline main 19435af: 648 passed, 8 skipped (from the audit).

| PR | Branch | Finding | Draft PR | Head | pytest passed / failed / skipped |
|---|---|---|---|---|---|
| PR-1 | fix/grain-integrity-gates | F-H1 | #50 | 9cfdac0 | 655 / 0 / 8 |
| PR-2 | fix/request-scope-gate | F-H2 | #51 | dd84da7 | 663 / 0 / 8 |
| PR-3 | fix/money-column-contracts | F-M1, F-M2 | #52 | 9d9a6ae | 659 / 0 / 8 |
| PR-4 | fix/typed-source-loading | F-M3, F-M4, F-L8 | #53 | 4874a3a | 658 / 0 / 8 |
| PR-5 | fix/fixture-pinning | F-M5 | #54 | 25c335f | 655 / 0 / 8 |
| PR-6 | fix/ast-repair-rewrite | F-M6 | #57 | 5dad571 | 657 / 0 / 8 |
| PR-9 | fix/cli-hygiene | F-L1, F-L2, F-L5 | #58 | af7b593 | 655 / 0 / 8 |
| PR-10 | fix/profiling-pii-hardening | F-L6, F-L7 | #59 | 6edcfe5 | 655 / 0 / 8 |
| PR-11 | fix/docs-truth-pass | F-L3, F-M9 | #60 | 5574bdf | 656 / 0 / 8 |

The 8 skips everywhere are the Snowflake tests gated on credentials. Each PR body has acceptance criteria, real failing-before and passing-after output, the gate table, the merge order and a Handoff section. Each branch has specs/<slug>.md (PR-1 to PR-5 had them already).

Merge order (also in every PR body):
1. PR-1 #50, then PR-2 #51.
2. PR-3 #52, rebased on PR-1 (shared `_schema_yml` and `quality/interview.py`).
3. PR-4 #53, then PR-5 #54 rebased on PR-4. PR-5 adds `repin_fixture_tree` to the mutated-fixture tests from PR-1, PR-3 and PR-4.
4. PR-6 #57, PR-9 #58 and PR-10 #59. These are independent of each other and of PR-1 to PR-5.
5. #55 (Sofien's README rewrite, open).
6. PR-11 #60 last: rebase it on #55, put the benchmark-metrics markers around #55's results table, and regenerate with `uv run aide interview benchmark --json > /tmp/b.json && uv run python scripts/update_benchmark_readme.py /tmp/b.json`. PR-1 and PR-3 change the counts (PR-1: 43 dbt tests, 35 quality checks), and `tests/integration/interview/test_benchmark_docs.py` fails until the README is regenerated. That is intended.

Notes for the next session:
- Until PR-9 is merged, the test suite rewrites the tracked `synthetic/vantara/expected/{full,tiny}/summary.json`. Revert them before each commit. After PR-9, `git status` stays clean after `pytest`.
- The gate script used this session runs the full suite per branch against its own database (createdb per branch), because the integration tests TRUNCATE the control-plane tables. Parallel runs on one Mac took 30 to 90 minutes each.
- PR-10 does not sample live Snowflake rows: the real connector got exact keys and a duplicate estimate from its existing stats, but no `SAMPLE (n ROWS)`. That needs live credentials to validate.
- PR-11 leaves the GitHub repository description ("AI Data Engineer agentic platform"). It is a repo setting for Sofien to change by hand.
- PR-11 leaves the `INTERVIEW_REQUEST` text mismatch (third F-L3 bullet) to the PR-2 area.

Deferred until Sofien merges or closes PR #47 (console wording, open since 3 Oct):
- PR-7 login throttling (F-M7)
- PR-8 honest runtime labels (F-M8, F-L4)

Merge-order note: PR-1, PR-3 and PR-11 overlap. State the intended merge order in each PR body.

## Week 1 upgrades (approved by Sofien, start after Phase 2)
- (a) Read-only MCP server over app/gateway.py, using stdio plus optional HTTP.
  - Tools: list runs, get a run's scorecard, generate and validate a read-only SELECT.
  - No writes.
  - Tests, plus setup docs for Claude Code and Codex.
- (b) Plain-English Text2SQL question box, in both the API and the console.
  - Reuse generate_sql_query (classify_sql, scope checks, EXPLAIN validation).
  - Show the SQL and the validation result.
- OpenTelemetry and model_calls cost tables already exist (ADR-018). No Langfuse work is needed.

## Phase 3 validation (later)
- An end-to-end test suite on a golden synthetic dataset.
- DeepEval on the LLM parts (faithfulness and correctness).
- Runs nightly or manually; never blocks merges.

## How to work
- Test-first: write a failing regression test before each fix.
- One branch per change: fix/<slug> or codex/<slug>, cut from origin/main.
- Write specs/<slug>.md for each change.
- Gates: ruff, ruff format, mypy (strict), lint-imports, alembic, pytest. All must be green before a draft PR.
- Tests need Postgres. Set AIDE_DATABASE_URL and AIDE_TEST_DATABASE_URL, e.g. postgresql+psycopg://postgres:postgres@127.0.0.1:5433/aide (local container datapilot-pg, postgres:16, `docker start datapilot-pg`; stopped at the end of each session). Snowflake tests skip without credentials.
- Before each commit, revert any rewrite of synthetic/vantara/expected/full/summary.json; the suite rewrites it (F-L5).
- Each PR body has: acceptance criteria, real test output, merge order, and a Handoff section.
- CI runs locally only, with zero GitHub Actions spend. If a workflow is touched, use path filters and concurrency cancel-in-progress, with no schedules and no retries.
- Keep AGENTS.md and CLAUDE.md in sync and current. They are identical and were last edited 9 Dec 2026 (docs/handoff), with the current working rules on top.

## Hard rules
- Never merge, force-push or touch main. Merging needs Sofien's OK; Griller reviews at merge time, after tests are green.
- Synthetic data only, never real personal data.
- Don't change secrets, CI schedules or the Railway deploy.
- No outbound messages, issue comments or Notion writes unless Sofien asks.
- Never claim something works without real evidence: SHA, command and counts.
- At the end of every session, report each PR link, its head SHA and its pass/fail counts.

## Session log
- 9 Dec 2026 (Claude Code, worktree ~/Developer/AIDataEngineer-phase2):
  - Committed this file (#56).
  - Re-verified PR-1 to PR-5 (#50 to #54), all green, and added re-verification and Handoff sections to their bodies.
  - Built PR-6, PR-9, PR-10 and PR-11 test-first from origin/main 19435af (#57 to #60).
  - Synced AGENTS.md and CLAUDE.md.
  - Not started, as instructed: the MCP server, Text2SQL and Phase 3.
  - No merges, no pushes to main, no GitHub Actions runs, no issue comments, no Notion writes, no secrets or deploy changes.
