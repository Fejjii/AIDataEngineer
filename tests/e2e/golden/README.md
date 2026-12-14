# Golden synthetic dataset (Phase 3 validation)

A small, hand-written Vantara estate whose every expected output can be checked
with pencil and paper. All names, emails, phone numbers and ids are synthetic:
domains are `*.example` or `example.org` and phone numbers use the fictional
`555` range.

| Path | What it is | Edited by |
|---|---|---|
| `vantara/fixtures/tiny/v1/csv/**.csv` | 12 Vantara source tables (the pipeline input) | hand |
| `vantara/fixtures/tiny/v2/csv/**.csv` | v1 with `INVOICE_STATUS` renamed to `STATUS` | `build.py` |
| `vantara/fixtures/tiny/manifest.json` | per-CSV SHA-256 pins | `build.py` |
| `sources/invoice_feed.csv` | an intake feed with planted issues | hand |
| `sources/invoice_feed.{json,parquet,sql}` | the same feed as JSON, Parquet and a SQL script | `build.py` |
| `expected.json` | the hand-computed expected outputs below | hand |

Regenerate derived files after editing a hand-written one:
`uv run python -m tests.e2e.golden.build`. `test_derived_files_are_up_to_date` fails
when a derived file is stale. Never regenerate `expected.json` from a pipeline run.

## How the product ingests each format

The product has exactly one ingestion path: the pinned Vantara CSV load
(`profiling/fixtures.py` for the read-only warehouse, `connectors/snowflake/manifest.py`
for DEV). There is no JSON, Parquet or SQL-script input (audit section 3, "Ingestion").
So:

* The **CSV** tree drives the full pipeline: ingestion, profiling, Digital Twin,
  governed gateway, dbt generation and execution, dbt tests, quality checks,
  schema-drift repair, Verifier, PostgreSQL storage and the HTTP API.
* The **JSON, Parquet and SQL** copies of the intake feed are landed by one shared
  test loader (`tests/e2e/golden_feed.py`: raw text table, then `TRY_CAST` to the
  declared types). The product's own `profile_dataset`, `sample_dataset` and
  profiling-engine masking then run on the landed table. Every format must land
  the same typed rows and produce the same profile.

## The Vantara tables (v1)

Row counts: customers 3, invoices 5, invoice_lines 8, payments 6, refunds 2,
subscriptions 3, plans 3, accounts 4, contacts 3, account_crosswalk 2,
opportunities 2, tickets 2.

Invoices (`CUSTOMER_ID`, `CURRENCY`, `ISSUE_DATE`, `TOTAL_AMOUNT`):

| id | customer | currency | issued | total | line ids (amounts) |
|---|---|---|---|---|---|
| 101 | 1 | EUR | 2026-05-01 | 300.00 | 1001 (200.00), 1002 (100.00) |
| 102 | 1 | `€` | 2026-05-01 | 50.00 | 1003 (50.00) |
| 103 | 2 | USD | 2026-05-02 | 200.00 | 1004 (150.00), 1005 (50.00) |
| 104 | 3 | GBP | 2026-05-03 | 75.50 | 1006 (75.50) |
| 105 | -1 (unknown) | EUR | 2026-05-04 | 40.00 | 1007 (25.00), 1008 (15.00) |

Payments (`INVOICE_ID`, `PAYMENT_REF`, `AMOUNT`, `PAID_AT`, `_LOADED_AT`):

| id | invoice | ref | amount | paid at | UTC day | loaded | kept? |
|---|---|---|---|---|---|---|---|
| 1 | 101 | PAY-101 | 300.00 | 2026-05-10T09:00+00:00 | 05-10 | 06:00 | yes |
| 2 | 102 | PAY-102 | 50.00 | 2026-05-10T23:30**-02:00** | **05-11** | 06:00 | yes |
| 3 | 103 | PAY-103 | 120.00 | 2026-05-12T10:00+00:00 | 05-12 | 06:00 | **no**: same invoice + ref as 4, loaded earlier |
| 4 | 103 | PAY-103 | 120.00 | 2026-05-12T10:00+00:00 | 05-12 | **07:00** | yes |
| 5 | 104 | PAY-104 | 75.50 | 2026-05-13T08:00+00:00 | 05-13 | 06:00 | yes |
| 6 | 105 | PAY-105 | 10.00 | 2026-05-14T12:00+00:00 | 05-14 | 06:00 | yes |

Refunds: refund 1 = 30.00 on payment 1 (2026-05-20); refund 2 = 20.00 on payment 3
(2026-05-21). Payment 3 is the dropped duplicate, but refunds join the raw staged
payments, so refund 2 still counts against invoice 103 (USD, customer 2).

CRM: accounts 1 (`acme.example`, updated 2026-01-10) and 2 (`www.Acme.example`,
updated 2026-03-15) normalise to the same website, so only account 2 survives
deduplication. Account 3 survives on its own. Account 4 is deleted and excluded.

### Hand computation of the mart

`mart_customer_revenue_daily` has one row per customer × UTC day × canonical
currency. `customer_sk = md5(customer_id)`; invoice 105's customer `-1` maps to
`md5('-1')`, the unknown customer. `€` folds into `EUR`; there is no FX conversion.

| customer | day | cur | invoiced | paid | refunded | net paid | from |
|---|---|---|---|---|---|---|---|
| 1 | 05-01 | EUR | 350.00 | 0 | 0 | 0 | lines 1001+1002+1003 = 200+100+50 |
| 1 | 05-10 | EUR | 0 | 300.00 | 0 | 300.00 | payment 1 |
| 1 | 05-11 | EUR | 0 | 50.00 | 0 | 50.00 | payment 2 (23:30 −02:00 = 01:30 UTC next day) |
| 1 | 05-20 | EUR | 0 | 0 | 30.00 | −30.00 | refund 1 |
| 2 | 05-02 | USD | 200.00 | 0 | 0 | 0 | lines 1004+1005 |
| 2 | 05-12 | USD | 0 | 120.00 | 0 | 120.00 | payment 4 (3 dropped) |
| 2 | 05-21 | USD | 0 | 0 | 20.00 | −20.00 | refund 2 |
| 3 | 05-03 | GBP | 75.50 | 0 | 0 | 0 | line 1006 |
| 3 | 05-13 | GBP | 0 | 75.50 | 0 | 75.50 | payment 5 |
| −1 | 05-04 | EUR | 40.00 | 0 | 0 | 0 | lines 1007+1008 |
| −1 | 05-14 | EUR | 0 | 10.00 | 0 | 10.00 | payment 6 |

11 rows. Totals: invoiced 665.50, paid 555.50, refunded 50.00, net paid 505.50.
By currency (invoiced / paid / refunded / net): EUR 390.00 / 360.00 / 30.00 / 330.00;
USD 200.00 / 120.00 / 20.00 / 100.00; GBP 75.50 / 75.50 / 0 / 75.50.

Model row counts: `int_payments_deduplicated` 5, `int_customer_deduplicated` 2,
`int_customer_conformed` 3, `dim_customer` 4 (3 + unknown), `dim_plan` 3,
`dim_date` 4 (distinct issue dates), `fct_invoice_line` 8, `fct_payment` 5,
`fct_invoices` 5.

The repo's independent oracle (`aide.quality.business_oracle`, no dbt SQL) gives
the same 11 rows for v1 and v2 (`test_repo_oracle_agrees_with_the_hand_computed_mart`).

## Planted issues and what must catch them

Each planted issue is applied to a temporary copy of the tree, in v1 and v2, and
the manifest is re-pinned (the bad data arrives through a correctly pinned
delivery), except P6, which changes a file after pinning.

| id | plant | finding | before the fix | after the fix |
|---|---|---|---|---|
| P1 | invoice 101's header row duplicated | F-H1 (**fixed by #50**) | every gate PASS; invoiced 965.50 (+300.00, lines fan out), paid 855.50 (+300.00), refunded 80.00 (+30.00); `fct_invoice_line` 10 rows | a gate fails, Verifier ≠ PASS |
| P2 | line 1004 `AMOUNT` blank | F-M1 (**fixed by #52**) | PASS; invoiced 515.50 (−150.00) | a gate fails |
| P3 | payment 5 `AMOUNT` = −75.50 | F-M2 (**fixed by #52**) | PASS; paid 404.50 (−151.00) | a gate fails |
| P4 | invoice 104 `TOTAL_AMOUNT` = `abc` (type drift) | F-M3 (**fixed by #53**) | raw DuckDB `ConversionException` | classified `SOURCE_DATA_INVALID`, value not echoed |
| P5 | `refunds.csv` header only (legitimately empty) | F-M4 (**fixed by #53**) | `EXECUTE_FAILED` | runs; 9 mart rows; invoiced 665.50, paid 555.50, refunded 0.00 |
| P6 | line 1001 `200.00` → `900.00` after pinning | F-M5 (**fixed by #54**) | loads silently | classified `SOURCE_DATA_INVALID` |
| P7 | off-scope business request | F-H2 (**fixed by #51**) | Verifier PASS | blocked, no generated models |

Contact PII (emails, phones) must never reach PostgreSQL in clear text, and
staging masks `email`/`phone` to `***`. Checked on every golden run.

## The intake feed (`sources/invoice_feed.*`)

8 rows, columns `INVOICE_ID, CUSTOMER_ID, CURRENCY, ISSUE_DATE, TOTAL_AMOUNT,
BILLING_EMAIL, NOTES`. Planted: row 7 is an exact duplicate of row 1; row 3 has a
null amount; row 4 has amount `abc` (in JSON a string where the other rows hold
numbers); row 8 has date `not-a-date`; row 6 has a null email; rows 5 and 6 hide
a phone number and an email inside the free-text `NOTES`.

Typed profile, hand-computed (ratios over 8 rows):

| column | nulls | distinct | min | max |
|---|---|---|---|---|
| INVOICE_ID | 0 | 7 → 0.875 (201 twice) | 201 | 207 |
| CUSTOMER_ID | 0 | 3 → 0.375 | 1 | 3 |
| CURRENCY | 0 | 4 → 0.5 (`€` kept raw) | | |
| ISSUE_DATE | 1 → 0.125 (`not-a-date`) | 6 → 0.75 | 2026-06-01 | 2026-06-06 |
| TOTAL_AMOUNT | 2 → 0.25 (blank, `abc`) | 5 → 0.625 | 10.00 | 120.00 |
| BILLING_EMAIL | 1 → 0.125 | 3 → 0.375 | | |
| NOTES | 1 → 0.125 | 6 → 0.75 | | |

Type-cast failures: `TOTAL_AMOUNT` 1, `ISSUE_DATE` 1. No candidate key (best is
0.875). Expected masking: `BILLING_EMAIL` masked by name; `+1-555-0199` and
`cy.placeholder@example.org` inside `NOTES` must not appear in profiles or samples
(F-L7, **fixed by #59**). A separate 200-row table with one repeated id (0.995 unique)
must not be reported as a key and must report one duplicate group (F-L6, **fixed by #59**).

## Findings this suite records that are not in the audit

* **E2E-1:** the connector-level `profile_dataset` returns raw `min`/`max` for a
  name-sensitive column (`BILLING_EMAIL` min = a raw email). The profiling engine's
  `mask_profile_columns` strips them, so the pipeline's persisted profiles are clean;
  any other caller of the capability got raw PII. **Fixed by #59**: the connectors now
  mask a sensitive column's min/max whole (`mask_profile_bound`).
* **E2E-2:** the recorded ModelDesign declares the mart grain as
  `customer_sk, date_day`, but the generated mart and the `mart_grain_unique`
  quality check use `customer_sk, date_day, currency`. No fix PR yet.

## Running

```bash
# Postgres 16 must be reachable; tests TRUNCATE the control-plane tables.
export AIDE_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5435/aide
export AIDE_TEST_DATABASE_URL=$AIDE_DATABASE_URL
uv run pytest tests/e2e -rxX            # or: uv run pytest -m e2e_golden
```

Tests marked `xfail(strict=True)` name a finding id. When the fix for that finding
lands, the test passes, strict xfail reports it as a failure, and the fix PR must
delete the marker.

## DeepEval suite (opt-in, never in the merge gate)

`evals/deepeval/test_llm_judge.py` judges the product's LLM-shaped outputs with
DeepEval: **faithfulness** (is every claim supported by the golden schemas and
facts?) and **correctness** (GEval against a hand-written expected output). The
cases are built in `tests/e2e/llm_eval_cases.py`:

| case | actual output judged | metrics |
|---|---|---|
| `propose_model_design` | recorded ModelDesign for the dedup, fact and mart models | faithfulness, correctness |
| `generate_sql_query` | recorded slice SQL, explanation and assumptions | faithfulness, correctness |
| `interpret_requirement` | recorded RequirementSpec for an in-scope request | faithfulness, correctness |
| `interpret_requirement_off_scope` | the same replay for a churn/BigQuery request | correctness must **fail** (negative control for F-H2) |

The product has no live model (F-M9), so these judge the recorded outputs the
pipeline acts on. When a provider adapter lands, point the cases at its output.

* It lives outside `testpaths`, so `uv run pytest` never collects it.
* It skips itself unless `AIDE_EVAL_JUDGE_API_KEY` is set. An ambient
  `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` does not enable it.
* `deepeval` is not a project dependency and is not in `uv.lock`; it is added for
  the run only. Telemetry is opted out.
* With the key set it makes **real, billed** calls: 7 judge tests, each several
  judge requests. Run it manually, or from a nightly job once one is approved.

```bash
export AIDE_EVAL_JUDGE_API_KEY=...            # an Anthropic API key, never committed
export AIDE_EVAL_JUDGE_MODEL=claude-opus-5-5  # optional; this is the default
uv run --with deepeval==4.3.7 pytest evals/deepeval -m deepeval -rs
```

No CI workflow runs it yet. A future workflow must be `workflow_dispatch` only,
with `concurrency: cancel-in-progress`, no schedule, and the key read from a
repository secret.
