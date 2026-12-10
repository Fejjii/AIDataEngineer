# Spec: Griller round-1 hardening (follow-ups to #50, #52, #53, #57)

Non-blocking items from Griller's round-1 review of the Phase 2 fix PRs, in one PR.

## Scope

1. **#57, repair diff fails closed** (`src/aide/repair/diff.py`). `_parse` caught only
   `ParseError`; a tokenizer error (`TokenError`, e.g. an unterminated string or `$$`)
   escaped and crashed the validator, and a parse failure on both sides made every AST
   signature empty, so a textual rename of unparseable SQL was accepted. `_parse` now
   catches every `SqlglotError`, and `parsed_diff` marks the diff `other_sql_changed` (so
   `broader_than_allowed`) whenever either side cannot be parsed.
2. **#50, orphan invoice lines fail the revenue check** (`src/aide/quality/interview.py`).
   `invoice_line_total_matches_source_lines` used an `EXISTS` semi-join on the expected
   side, so lines whose invoice header is missing dropped out of both sides and the check
   passed. The expected side now sums every source line with no join; duplicated headers
   still cannot multiply it.
3. **#52, refunds summed per payment** (`src/aide/quality/interview.py`).
   `refunds_within_payment` compared each refund row with its payment, so partial refunds
   that each fit but together exceed the payment passed. Refunds are now summed per
   payment. The check also gets its first failing-case tests.
4. **#53, compact ISO dates are invalid** (`synthetic/vantara/validation.py`). Python's
   `date.fromisoformat` / `datetime.fromisoformat` accept the basic form (`20250326`,
   `20260109T162117`); DuckDB then failed the load with a `ConversionException` that echoed
   the whole CSV line. DATE and TIMESTAMP values must now be extended ISO 8601, so the
   value fails validation with a `SourceDataInvalidError` naming the file, column and row
   only.

## Acceptance criteria

- `tests/unit/repair/test_parse_fail_closed.py`: tokenizer and parser errors on either side
  are rejected, never raised; a valid rename is still accepted.
- `tests/unit/quality/test_grain_integrity.py::test_lines_without_an_invoice_header_fail_the_revenue_check`.
- `tests/unit/quality/test_money_contracts.py`: a single over-refund and partial refunds
  summing above the payment fail `refunds_within_payment`; partial refunds within it pass.
- `tests/unit/connectors/test_source_validation.py::test_compact_dates_fail_validation_without_echoing_the_line`
  for both the offline install and the DEV load.
- Control fixtures stay green; full gates green.
