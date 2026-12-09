# Data Pilot AI: handoff (as of 7 Dec 2026)

Repo: Fejjii/AIDataEngineer (public, Python; personal Fejjii account). Owner: Sofien Fejji.
From now on, work runs in Claude Code or Codex, whichever has usage. Commit this file as docs/HANDOFF.md and update it at the end of every session so either tool can pick up.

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
Pushed, one commit each. Draft PRs and test counts are NOT yet verified: confirm a green draft PR exists for each.
- PR-1 fix/grain-integrity-gates (F-H1) at 9cfdac0
- PR-2 fix/request-scope-gate (F-H2) at dd84da7
- PR-3 fix/money-column-contracts (F-M1, F-M2) at 9d9a6ae
- PR-4 fix/typed-source-loading (F-M3, F-M4, F-L8) at 4874a3a
- PR-5 fix/fixture-pinning (F-M5) at 25c335f

To do. Earlier unfinished edits were never pushed, so start these fresh from origin/main:
- PR-6 fix/ast-repair-rewrite (F-M6): sqlglot column substitution, plus a validator update.
- PR-9 fix/cli-hygiene (F-L1, F-L2, F-L5): run from any cwd, temp cleanup, tests must not mutate tracked files, honour --output-root.
- PR-10 fix/profiling-pii-hardening (F-L6, F-L7): exact-uniqueness keys, duplicate groups, budget enforcement, value-based PII masking.
- PR-11 fix/docs-truth-pass (F-L3, F-M9): README numbers generated from the benchmark JSON plus a doc test; honest "recorded model outputs" wording.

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
- Tests need Postgres. Set AIDE_DATABASE_URL and AIDE_TEST_DATABASE_URL, e.g. postgresql+psycopg://postgres:postgres@127.0.0.1:5432/aide. Snowflake tests skip without credentials.
- Before each commit, revert any rewrite of synthetic/vantara/expected/full/summary.json; the suite rewrites it (F-L5).
- Each PR body has: acceptance criteria, real test output, merge order, and a Handoff section.
- CI runs locally only, with zero GitHub Actions spend. If a workflow is touched, use path filters and concurrency cancel-in-progress, with no schedules and no retries.
- Keep AGENTS.md and CLAUDE.md in sync and current. AGENTS.md was last edited 13 Oct.

## Hard rules
- Never merge, force-push or touch main. Merging needs Sofien's OK; Griller reviews at merge time, after tests are green.
- Synthetic data only, never real personal data.
- Don't change secrets, CI schedules or the Railway deploy.
- No outbound messages, issue comments or Notion writes unless Sofien asks.
- Never claim something works without real evidence: SHA, command and counts.
- At the end of every session, report each PR link, its head SHA and its pass/fail counts.
