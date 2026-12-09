# Spec: AST-aware bounded repair rewrite (audit PR-6, finding F-M6)

## Problem

The one allow-listed repair renames `INVOICE_STATUS` to `STATUS` in
`models/staging/stg_billing__invoices.sql`. Both the proposer and the validator used the same
whole-word regex (`repair/diff.py:_word_replace`):
- The rewrite also changed string literals and comments, for example
  `'INVOICE_STATUS' as label` became `'STATUS' as label`. The validator compared the patch with
  the same regex rewrite, so it reported `broader=False, other_sql_changed=False`: a data
  change passed as a column-only repair.
- A valid rename of a column referenced twice (`INVOICE_STATUS`, `upper(INVOICE_STATUS)`) was
  blocked. `_column_replacements` listed the mapping once per reference, so it no longer
  equalled the single expected mapping, and the diff was marked broader.
- An alias spelled the same as the column (`INVOICE_STATUS as INVOICE_STATUS`) was renamed
  too, which changes the model's output columns.

## Evidence (Phase 1 audit, `AUDIT_REPORT.md` §6 F-M6)

- `replace_column_reference("select INVOICE_ID, INVOICE_STATUS as invoice_status, 'INVOICE_STATUS' as label from src", …)`
  returned `… STATUS as invoice_status, 'STATUS' as label …`, and `parsed_diff(...)` returned
  `broader=False other_sql_changed=False`.
- A rename where the column appears twice (`upper(INVOICE_STATUS)`) gave `broader=True`.

## Scope of this PR

- `replace_column_reference` rewrites identifier tokens only. It skips string literals, `--`
  and `/* */` comments, and Jinja `{{ }}`, `{% %}` and `{# #}` blocks, and it keeps any
  identifier that follows `AS` (an alias). The file keeps its formatting and Jinja, so the
  written dbt model is otherwise byte-identical.
- The validator builds its expectation from the sqlglot AST: it renames only `exp.Column`
  nodes named `from_column` in the parsed original and compares canonical SQL. Canonical
  sqlglot SQL keeps literals and comments, so a changed literal or comment is
  `other_sql_changed`. Jinja segments must also be unchanged, which covers `{# #}` comments
  that the Jinja stripper drops before parsing.
- `_column_replacements` reports each distinct mapping once, so N references to the renamed
  column are one `(INVOICE_STATUS, STATUS)` mapping. A partial rename (one reference left
  behind) is still blocked by the AST comparison.

## Acceptance criteria

1. The rewrite keeps `'INVOICE_STATUS'` literals, SQL comments and Jinja comments unchanged.
2. A patch that changes a literal or a comment is `other_sql_changed` and
   `broader_than_allowed`.
3. A rename of a column referenced more than once is accepted with replacements
   `(("INVOICE_STATUS", "STATUS"),)`. A partial rename is blocked.
4. An alias spelled like the column is not renamed, and the grain is unchanged.
5. The existing repair tests and the Interview MVP drift-repair path are unchanged and green.

## Merge order

Independent of PR-1 to PR-5. It touches only `repair/diff.py` and new tests, so it can merge
in any position after PR-1.

## Test plan

- Unit: `tests/unit/repair/test_ast_repair_rewrite.py` (new), `tests/unit/repair/test_validate_repair.py`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`, `alembic upgrade head`, `alembic check`.
