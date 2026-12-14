# Spec: Griller round-2 follow-ups (C1, C2, C3, strict number parsing)

## Problem

Griller's final round-2 review passed #59 (audit PR-10) with three follow-ups. A fourth gap
was found in source validation:

- **C1.** `specs/profiling-pii-hardening.md` promises to mask national trunk-0 numbers with
  at least 9 digits and `00`-prefixed international numbers. `aide.domain.pii` only matched
  them when every group after the prefix had 1 to 4 digits. German numbers usually keep the
  subscriber number in one long group, so `0176 12345678` and `0049 176 12345678` were left
  in clear text.
- **C2.** A sampled fake-connector profile counted duplicate groups on the sample only. In the
  audit case (300k rows, 3,000 duplicated `ORDER_ID`, `max_rows=1000`) the sample holds no
  duplicate pair, so the profile reported `duplicate_groups_estimate=0`. Downstream, that
  reads as "no duplicates".
- **C3.** Neither the IBAN mod-97 check (`iban_checksum_ok`) nor the real Snowflake
  connector's top-value redaction had a direct test.
- **Number parsing.** `synthetic.vantara.validation` parsed `DOUBLE` with `float()` and
  `INTEGER`/`BIGINT` with `int()`. Python accepts `nan`, `inf`, `-Infinity`, `1e400` (it
  overflows to `inf`) and `1_000`, so those values passed validation as numbers.

## Scope of this PR

- `aide.domain.pii`:
  - The national pattern accepts groups of 2 to 8 digits after the trunk prefix, including a
    single group (`0176 12345678`, `030 12345678`, `0176-12345678`).
  - The `00`-prefixed pattern accepts a single group too (`0049 176 12345678`,
    `0049 17612345678`).
  - The `00`-prefixed pattern accepts groups of up to 12 digits, because E.164 allows that
    many after a short country code.
  - Both patterns still need at least 9 digits in total, so `0800 1234`, `05 2026` and
    `01-02-2026` stay readable.
  - Found while testing: a national match no longer runs into a following time, so
    `05-06-2026 10:00` is not turned into `***:00`. This was already broken on main. A phone
    number followed by a plain colon (`020 7946 0958: ok`) is still masked.
- `duplicate_groups_estimate` becomes `int | None` on `ProfileDatasetOutput`,
  `DatasetProfileArtifact` and `AssetProfileEvidence`. `None` means unknown.
  - The fake connector reports `None` whenever the profile is sampled. A sample can prove that
    duplicates exist but never that none do, and a count taken on a sample is not a count for
    the table.
  - The real connector keeps its integer. Its column statistics cover every row, since live
    row sampling is not in place yet.
  - The profiling engine keeps exact full-table duplicate queries: payments by
    `INVOICE_ID+PAYMENT_REF`, CRM accounts by `WEBSITE_DOMAIN`. With a sampled connector
    profile, the artifact reports the full-table count when it is greater than zero, and
    `None` otherwise.
- Tests only, for C3:
  - `iban_checksum_ok` is tested on valid IBANs (compact, spaced, lower case, DE/GB/NL/FR) and
    on invalid ones (wrong check digits, wrong length, too short, dashes, over 34 characters).
    An IBAN-shaped token with a bad checksum stays readable.
  - `RealSnowflakeConnector.profile_dataset` is driven through an isolated session double.
    Emails, phones and IBANs in a free-text column's top values are masked inline, and a
    name-sensitive column's top value is masked whole. Counts and order are kept. Profile
    min is redacted too.
- `synthetic.vantara.validation`:
  - `INTEGER` and `BIGINT` must match `[+-]?[0-9]+` (ASCII digits).
  - `DOUBLE` must be a plain decimal or exponent literal and must be finite after parsing.
  - `nan`, `inf`, `Infinity`, `1e400` and `1_000` fail with `SOURCE_DATA_INVALID`. The
    message names the column and row and never echoes the value.

## Acceptance criteria

1. `0176 12345678` and `0049 176 12345678` are masked in any text column, by both masking
   layers.
2. Short national shapes, dates and `05-06-2026 10:00` stay readable. All existing non-PII
   cases are unchanged.
3. A sampled fake profile of the audit case reports `duplicate_groups_estimate is None`. An
   unsampled profile still reports the exact count (0 or 30).
4. Through the profiling engine, a sampled profile with no full-table duplicate evidence
   carries `None` into `DatasetProfileArtifact` and `AssetProfileEvidence`. CRM accounts keep
   their exact `WEBSITE_DOMAIN` group count.
5. `iban_checksum_ok` and the real connector's top-value redaction have direct tests.
6. `nan`, `NaN`, `inf`, `-Infinity`, `1e400`, `1_000` and `1_000.50` fail validation for
   `DOUBLE`. `1_000` fails for `INTEGER` and `BIGINT`. Plain numbers (`12.50`, `-3`, `1e3`,
   `-2.5E-4`, `42`) still pass.
7. The Vantara tiny and full fixtures still validate, and the offline profiling, modelling and
   benchmark tests stay green.

## Remaining (not in this slice)

- Live Snowflake row sampling, which needs live credentials. When it lands, the real
  connector must report `None` for sampled profiles as the fake one does.

## Test plan

- Unit: `tests/unit/connectors/test_profiling_hardening.py`,
  `tests/unit/connectors/test_source_validation.py`,
  `tests/unit/profiling/test_sampled_duplicate_groups.py`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`, `alembic upgrade head`, `alembic check`.
