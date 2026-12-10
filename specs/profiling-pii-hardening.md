# Spec: profiling and PII hardening (audit PR-10, findings F-L6, F-L7)

## Problem

- **F-L6.** `profile_dataset` (fake and real Snowflake connectors) had three gaps:
  - It advertised any column with `uniqueness >= 0.99` and no nulls as a candidate key, so a
    column with 1% duplicated values was a "key".
  - It hard-coded `duplicate_groups_estimate=0`.
  - It ignored the budget: it profiled every row whatever `budget.max_rows`,
    `budget.max_seconds` and `sample_fraction` said.
  The audit profiled 300k rows with 3,000 duplicate `ORDER_ID` under `max_rows=1000,
  max_seconds=1` and got `candidate_keys=[('ORDER_ID',)]`, `duplicate_groups_estimate=0`.
- **F-L7.** Masking was column-name based only. `mask_row` left `NOTES: "contact
  jane.doe@example.com"`, `BILLING_ADDRESS`, `IBAN` and `TAX_ID` in clear text.

## Scope of this PR

- `aide.connectors.snowflake.profile_keys` (shared by the fake and real connectors):
  - `exact_candidate_key`: a single-column candidate key needs no nulls and
    `distinct_count == rows` (`uniqueness_ratio = 1.0`) over every row of the table. A sample
    can show that a column is not a key but never that it is one, so a sampled profile
    reports no candidate keys (round 2: with 300k rows, 3,000 duplicated `ORDER_ID` and
    `max_rows=1000`, a 1,000-row sample looked exactly unique and brought the false key back).
  - `is_near_key`: uniqueness ≥ 0.99 and no nulls, but not exact. Duplicate groups are
    counted on these columns.
  - `profile_row_limit`: `min(row_count, budget.max_rows)`, further reduced by a
    `sample_fraction < 1`.
- Fake connector `profile_dataset`:
  - When the row limit is below the row count, it profiles a deterministic
    `reservoir(n ROWS) REPEATABLE (42)` sample, materialised once per call, and sets
    `sampled=True`. `row_count` still reports the full table.
  - It counts real duplicate groups (`GROUP BY … HAVING COUNT(*) > 1`) on near-key columns
    and reports the maximum.
  - It raises `RESOURCE_LIMIT` when `max_seconds` is exceeded.
  - Top values are ordered `count DESC, value` so ties are deterministic.
- Real connector `profile_dataset`:
  - It uses the same exact-key rule.
  - `duplicate_groups_estimate` comes from the statistics it already collects: the largest
    `row_count - distinct_count` over near-key columns. That equals the group count when every
    duplicate is a pair and is an upper bound otherwise.
  - Row sampling on live Snowflake is not in this slice (see Remaining).
- `aide.domain.pii`:
  - Shared name hints, with `ADDRESS`, `IBAN`, `TAX_ID`, `SSN`, `PASSPORT` and `BIRTH` added.
  - `redact_pii_text` masks emails (keeping the domain), IBANs (compact or spaced, any case,
    masked only when the ISO 13616 mod-97 check passes) and phone numbers inside any text:
    `+` international, `00`-prefixed international, North American `(555) 010-4477` /
    `555-010-4477`, and national trunk-0 numbers with at least 9 digits.
  - `redact_pii_value` applies it to strings, decoded bytes, and dict and list values
    (recursively; a nested key whose name looks sensitive is masked whole).
  - Dates, ISO timestamps, ids such as `INV-000123` and plain codes are not touched.
- Both masking layers (`connectors/snowflake/masking.py`, `profiling/masking.py`) apply
  `redact_pii_value` to every value of non-sensitive columns in `mask_row`. Profile top
  values and min/max are redacted too (`mask_profile_columns`, the connectors' top-value
  lists and `mask_profile_bound` for the connectors' min/max, which masks a sensitive
  column's min/max whole).

## Acceptance criteria

1. An exactly unique column is a candidate key with ratio 1.0, and the duplicate-group count is 0.
2. A column with 30 duplicated values in 3,000 rows (uniqueness 0.99) is not a candidate key,
   and `duplicate_groups_estimate == 30`.
3. With `max_rows=1000` on a 3,000-row table, the profile is `sampled`, top-value counts sum to
   1,000, and two runs give identical column profiles.
4. Exceeding `max_seconds` raises `RESOURCE_LIMIT`.
5. A sampled profile never reports an exact candidate key; the audit's 300k-row,
   3,000-duplicate, `max_rows=1000` case does not report `ORDER_ID`.
6. Emails, IBANs and phone numbers in any text column are masked, and `ADDRESS`, `IBAN` and
   `TAX_ID` columns are masked by name. Amounts, ids, dates and codes are unchanged.
   National, North American and `00`-prefixed phones, lower-case IBANs, values nested in
   dicts and lists, connector bytes, and profile min/max are masked too.
7. The offline Vantara profiling, modelling and benchmark tests stay green.

## Remaining (not in this slice)

- Row sampling for live Snowflake (`SAMPLE (n ROWS)` in `column_profile_batch_sql`). It needs
  live credentials to validate.
- Composite-key discovery.

## Merge order

Independent of PR-1 to PR-6 and PR-9. Merge after PR-9.

## Test plan

- Unit: `tests/unit/connectors/test_profiling_hardening.py`.
- Regression: `tests/unit/profiling`, `tests/connectors`, `tests/integration/profiling`,
  `tests/integration/interview/test_benchmark.py`, `tests/unit/modelling`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`, `alembic upgrade head`, `alembic check`.
