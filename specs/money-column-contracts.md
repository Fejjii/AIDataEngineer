# Spec: money column contracts (audit PR-3, findings F-M1, F-M2)

## Problem

1. **Null amounts (F-M1).** Null money amounts are silently dropped from revenue. No dbt test
   or runtime quality check covers money columns, and `sum()` ignores nulls on both sides of
   every reconciliation. The independent business oracle crashes on blank amounts
   (`decimal.InvalidOperation [ConversionSyntax]`).
2. **Negative amounts (F-M2).** Money columns have no sign or range checks. Payments
   multiplied by −1000 flow straight into the mart and every gate reports PASS.

## Evidence (Phase 1 audit, `AUDIT_REPORT.md` §5.2 and §6 F-M1, F-M2)

- `S2_null_line_amounts` (10% of `invoice_lines.AMOUNT` blank):
  - the pipeline reported `verifier: PASS`, `quality_failed: []`;
  - invoiced revenue was `45,260,781.28` (−9.80%), with `null_amount_lines=2050`;
  - the oracle raised `InvalidOperation: [<class 'decimal.ConversionSyntax'>]`.
- `S7_negative_payment_amounts` (every 7th payment × −1000):
  - the pipeline reported `verifier: PASS`, quality 33/33;
  - the mart showed `paid=-1,572,312,254.29`.
- Control fixtures (v1, v2), measured for this spec: no null and no negative amount in any
  money column, and no refund larger than its payment.

## Scope of this PR

- Generated `models/schema.yml` adds `not_null` on the money columns:
  - `stg_billing__invoice_lines.amount`
  - `stg_billing__invoices.total_amount`
  - `stg_payments__payments.amount`
  - `stg_payments__refunds.amount`
  - `fct_invoice_line.amount`
  - `fct_payment.amount`
- New runtime quality checks in `evaluate_interview_quality`:
  - `money_amounts_not_null`: zero null amounts across the staged and fact money columns
    above.
  - `money_amounts_non_negative`: zero negative amounts across the same columns.
  - `refunds_within_payment`: no refund exceeds its payment amount.
- `expect_business_correctness` becomes null-safe:
  - blank amounts are skipped, matching SQL `sum()` semantics, and counted in a new
    `null_amount_rows` field instead of raising;
  - an optional `csv_root` argument lets tests point the oracle at a mutated fixture copy.
- `dbt_utils.accepted_range` is not used: the project has no dbt packages, and the offline
  fake dbt only implements `not_null` and `unique`. Sign checks are runtime quality checks.

## Acceptance criteria

1. On the control fixtures (v1, v2), every schema test passes and every new check passes.
2. With 10% of invoice line amounts blank:
   - `not_null` on `stg_billing__invoice_lines.amount` fails;
   - `money_amounts_not_null` fails and the quality report fails;
   - the oracle returns without raising and reports `null_amount_rows > 0`.
3. With every 7th payment multiplied by −1000, `money_amounts_non_negative` fails and the
   quality report fails.
4. End to end, `run_interview_once` on the null-amount and negative-payment fixtures does not
   reach Verifier PASS.

## Merge order

This PR overlaps PR-1 (`fix/grain-integrity-gates`) in `generation/vantara.py`
(`_schema_yml`) and `quality/interview.py`. Merge PR-1 first, then rebase this PR. The edit to
`tests/unit/quality/test_business_correctness.py` is byte-identical in both PRs.

## Test plan

- Unit: `tests/unit/quality/test_money_contracts.py`.
- Integration: `tests/integration/interview/test_money_contracts_e2e.py`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`.
