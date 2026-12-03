# Spec: grain integrity gates (audit PR-1, finding F-H1)

## Problem

If the source has duplicate invoice headers, every `fct_invoice_line` row that joins to a
duplicated header fans out. Invoiced, paid and refunded revenue are inflated. Every gate still
reports PASS: dbt tests, all 33 runtime quality checks, reconciliation and the Independent
Verifier.

## Evidence (Phase 1 audit, `AUDIT_REPORT.md` §5.2 and §6 F-H1)

- Scenario `S1_duplicate_invoices` (50 duplicated invoice headers) produced
  `"tests": true, "verifier": "PASS", "quality_passed": true, "quality_failed": []`.
- The mart reported invoiced `50,565,545.33` against the oracle's `50,180,232.19` (+385,313.14).
  It also had `fct_lines=20700` against `distinct_line_ids=20500`.
- Root causes:
  1. The generated `models/schema.yml` has only `not_null` tests and no `unique` test on
     any grain key.
  2. `fct_invoice_line` inner-joins lines to invoice headers, so it fans out on duplicates.
  3. The reconciliation `invoice_currency_matches_source_lines` recomputes "expected" with
     the same `lines ⋈ invoices` join, so it cannot see the fan-out.
  4. The unit test asserts `count(*) == count(distinct invoice_line_id)`, but the runtime
     quality engine does not check it.

## Scope of this PR (smallest safe slice)

- Generate a dbt `unique` test on every model whose key is a true grain key. That is every
  model except `stg_product__plans` and `dim_plan`, which keep SCD plan history: one
  `plan_code` has two validity rows, so `plan_sk = md5(plan_code)` is not unique by design.
  `fct_invoices` is not a required model and is also excluded.
- Add the runtime quality check `fct_invoice_line_grain_unique`
  (`count(*) = count(distinct invoice_line_id)` on `fct_invoice_line`).
- Add the runtime reconciliation `invoice_line_total_matches_source_lines`. It compares
  `sum(mart.invoiced_amount)` with `sum(stg_billing__invoice_lines.amount)` over lines whose
  invoice exists, using a semi-join (`EXISTS`) and not an inner join, so duplicated headers
  cannot multiply the expected side.

Out of scope, as follow-ups:
- `relationships` tests.
- Deduplicating invoice headers in staging.
- A surrogate grain for `dim_plan`.

## Acceptance criteria

1. On the unmodified tiny fixtures (v1 and v2), every generated schema test passes and
   `evaluate_interview_quality` passes.
2. With one or more duplicated invoice headers:
   - at least the `unique` tests on `stg_billing__invoices.invoice_id` and
     `fct_invoice_line.invoice_line_id` fail;
   - `evaluate_interview_quality(...).passed` is `False`;
   - `fct_invoice_line_grain_unique` and `invoice_line_total_matches_source_lines` fail.
3. End to end, `run_interview_once` on a fixture tree with duplicated invoice headers does
   not reach Verifier PASS. The workflow is marked failed (`TESTS_FAILED`).
4. The offline benchmark on the committed fixtures still returns PASS, with no other
   regressions.

## Test plan

- Unit: `tests/unit/quality/test_grain_integrity.py` builds the generated project in DuckDB.
  It runs on the committed fixtures and on a tmp copy with duplicated invoice headers. It
  executes the generated schema tests through `FakeDbtConnector._generic_test`, the same code
  path as the offline demo, and runs `evaluate_interview_quality`.
- Integration: `tests/integration/interview/test_duplicate_invoice_headers.py` points the fixture
  roots at a tmp copy with duplicated headers (monkeypatch) and asserts that
  `run_interview_once` neither passes nor reaches Verifier PASS.
- Full gates: `pytest -q`, `ruff check .`, `ruff format --check .`,
  `mypy src tests asgi.py`, `lint-imports`.
