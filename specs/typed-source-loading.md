# Spec: validated source loading (audit PR-4, findings F-M3, F-M4, F-L8)

## Problem

1. **Raw crashes (F-M3).** A malformed or empty fixture file crashes the run with a raw DuckDB
   exception, before any workflow or evidence exists.
2. **Empty sources (F-M4).** A legitimately empty, header-only source table fails execution.
   `read_csv_auto` types every column of an empty file as `VARCHAR`, so
   `timezone('UTC', PAID_AT)` cannot bind.
3. **Naive loader code (F-L8).** `load_csvs_into_dev`:
   - has a dead `if … VANTARA_RAW: pass` guard;
   - parses the header with `split(",")`;
   - raises `IndexError` on a zero-byte file.

## Evidence (Phase 1 audit, `AUDIT_REPORT.md` §5.2 and §6 F-M3, F-M4, F-L8)

- **S3** (`TOTAL_AMOUNT="abc"`) crashed with `ConversionException: … Could not convert string
  "abc" to 'DOUBLE'` in `profiling/fixtures.py install_vantara_tables`.
- **S6** (zero-byte `refunds.csv`) crashed with
  `InvalidInputException: Error when sniffing file …refunds.csv`, in the same frame.
- **S5** (header-only `payments.csv`) ended `fail_reason=EXECUTE_FAILED`, with
  `BinderException … timezone(STRING_LITERAL, VARCHAR)`.

## Scope of this PR (smallest safe slice)

- New `synthetic.vantara.validation` (next to the fixture schema it checks; placed outside `aide.connectors` so `aide.orchestration -> aide.profiling.fixtures` keeps the "no vendor connector imports" contract):
  - `validate_source_csv(path, columns)` checks a fixture CSV against its declared schema
    (`synthetic.vantara.schema`). The file must be non-empty, the header (parsed with the
    `csv` module) must equal the declared column names in order, and every non-blank value
    in a `DOUBLE`/`INTEGER`/`BIGINT`/`BOOLEAN`/`DATE`/`TIMESTAMP` column must parse.
  - On failure it raises `SourceDataInvalidError`, a `ValueError` carrying
    `failure_class = FailureClass.SOURCE_DATA_INVALID`. The message names only the file,
    column, row number and a short reason. It never echoes cell values.
- `FailureClass.SOURCE_DATA_INVALID` is added. It is not in `REPAIRABLE_FAILURES`.
- `install_vantara_tables` (offline RO fake) and `load_csvs_into_dev` (DEV load) validate
  every file before loading it.
- `load_csvs_into_dev` changes:
  - it parses the header with the `csv` module;
  - it removes the dead `VANTARA_RAW` guard;
  - for a header-only file it creates the DEV table from the declared schema, with
    `TIMESTAMP` mapped to `TIMESTAMPTZ` to match what `read_csv_auto` infers for the
    committed ISO-8601 `+00:00` values. A legitimately empty source then builds zero-row
    facts.
  - Non-empty files keep `read_csv_auto`, so committed-fixture results are byte-for-byte
    unchanged.

Not in this slice (follow-up):
- **Typed tables for every DEV load.** Typing all DEV loads from `columns_for` (naive
  `TIMESTAMP`) would change the timezone semantics of `timezone('UTC', …)` in the generated
  models, so it needs its own change and oracle comparison.
- **FAILED workflow with evidence.** Turning a pre-workflow `SourceDataInvalidError` into a
  persisted FAILED workflow with evidence needs the fixture install to move out of
  `build_interview_stack` and into a gateway capability. Today the error is classified and
  raised before the workflow starts.

## Acceptance criteria

1. The committed v1/v2 fixtures validate cleanly, and the offline benchmark still PASSes.
2. A zero-byte CSV raises `SourceDataInvalidError(SOURCE_DATA_INVALID)` from both
   `install_vantara_tables` and `load_csvs_into_dev`. No raw DuckDB exception or
   `IndexError` escapes.
3. `TOTAL_AMOUNT="abc"` raises `SourceDataInvalidError` naming `TOTAL_AMOUNT`, and the
   message does not contain `abc`.
4. A header that does not match the declared schema raises `SourceDataInvalidError`.
5. A header-only `payments.csv` loads into DEV as a zero-row typed table, so
   `timezone('UTC', PAID_AT)` binds. End to end, the run does not fail with `EXECUTE_FAILED`.
6. End to end, `run_interview_once` on a zero-byte `refunds.csv` raises the classified error.

## Test plan

- Unit: `tests/unit/connectors/test_source_validation.py`.
- Integration: `tests/integration/interview/test_source_validation_e2e.py`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`.
