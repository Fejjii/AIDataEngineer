# Spec: Phase 3 end-to-end validation on a golden synthetic dataset

Branch `test/e2e-golden`. Test-only change: no product code changes.

## Problem

The Phase 1 audit (AUDIT_REPORT.md, PR #49) proved its findings with ad-hoc
harnesses on mutated copies of the 35,496-row tiny fixture. Nothing in the repo
runs the whole pipeline on a dataset small enough to check by hand, asserts the
exact business output, and tracks which planted defects the gates catch. Phase 2
fixes (#50 to #60) each add their own regression test, but no single suite shows
the state of all of them on one dataset.

## Scope

1. A golden synthetic dataset in `tests/e2e/golden/`: 12 hand-written Vantara
   tables (v1, v2 derived), a pinned manifest, and an intake feed in CSV, JSON,
   Parquet and SQL. Every expected output is hand-computed and documented in
   `tests/e2e/golden/README.md` and `tests/e2e/golden/expected.json`.
2. An end-to-end suite in `tests/e2e/` that runs the real offline stack on it:
   ingestion, profiling, Digital Twin, governed gateway, dbt generation and
   execution, dbt tests, quality checks, schema-drift repair, Verifier,
   PostgreSQL storage, and the token-gated HTTP API.
3. Planted issues P1 to P7, F-L6 and F-L7 probes, each a strict xfail naming its
   finding id, so it flips when the Phase 2 fix lands.
4. An opt-in DeepEval suite (`evals/deepeval/`) for faithfulness and correctness
   of the LLM-shaped outputs, outside `testpaths`, skipped unless
   `AIDE_EVAL_JUDGE_API_KEY` is set, with no new locked dependency.

Out of scope: product fixes, a CI workflow, live Snowflake, live LLM calls.

## Design notes

* The product reads fixtures from module-level paths. `golden_support.redirect`
  patches them to the golden tree, the same way the Phase 2 regression tests do.
  When fixture pinning (PR-5) lands, it also pins the golden manifest digest, so
  the suite keeps working after PR-5 without edits.
* `run_golden` is the body of `run_interview_once`, keeping the fake dbt
  connector so the test can read the built mart.
* The product has no JSON, Parquet or SQL ingestion. The feed is landed by one
  shared test loader, and the product's profiling, sampling and masking run on
  the landed table. This is stated in the README, not hidden.
* Strict xfail is deliberate: when a fix makes a test pass, the suite fails until
  the marker is removed, so a marker can never outlive its finding.

## Acceptance criteria

* AC1: On main, the golden run reaches Verifier PASS after one SCHEMA_MISMATCH
  repair, and the mart equals the 11 hand-computed rows exactly (totals invoiced
  665.50, paid 555.50, refunded 50.00).
* AC2: Every source table lands in DEV with its hand-counted row count, and 13
  model row counts match.
* AC3: The persisted evidence is 100% complete and matches the claimed digest;
  no raw contact email or phone appears in any PostgreSQL table.
* AC4: `POST /v1/interview/demo` on golden data returns 200 with VERIFIED, PASS,
  deterministic, 100% evidence; 401 without or with a wrong token; 400 with a body.
* AC5: All four feed formats land identical typed rows with the same cast
  failures (TOTAL_AMOUNT 1, ISSUE_DATE 1) and the same hand-computed profile.
* AC6: The repo's independent oracle agrees with the hand-computed mart for v1 and v2.
* AC7: Each planted-issue test is a strict xfail with its finding id on main,
  and fails on main for the documented reason (`--runxfail` output in the PR).
* AC8: Run against each Phase 2 branch head, exactly the xfails for that
  branch's findings flip, and no other e2e test changes outcome.
* AC9: The DeepEval suite is not collected by `uv run pytest`, skips without the
  key, collects 7 tests with deepeval installed, and makes no call during
  development. `uv.lock` is unchanged.
* AC10: ruff, ruff format --check, mypy strict, lint-imports, alembic upgrade
  head + check, and the full pytest suite are green.
