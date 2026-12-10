"""Griller round 1 on #57: the repair diff fails closed on any parse or tokenizer error.

If either side of the diff cannot be parsed or tokenized, the AST checks cannot prove the
change is a bounded column rename, so the diff must be rejected, never raise and never pass.
"""

from __future__ import annotations

import pytest

from aide.domain.repair import ACCEPTED_ARTIFACT_PATH, ParsedArtifactDiff
from aide.repair.diff import parsed_diff, replace_column_reference

FROM_COLUMN = "INVOICE_STATUS"
TO_COLUMN = "STATUS"

VALID_SQL = """{{ config(materialized='view') }}
select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status
from {{ source('billing', 'invoices') }}
"""
# Unterminated string literal: sqlglot raises TokenError, not ParseError.
TOKENIZER_ERROR_SQL = """select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status,
  'open as label
from {{ source('billing', 'invoices') }}
"""
DOLLAR_TOKEN_SQL = """select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status,
  $$ as label
from {{ source('billing', 'invoices') }}
"""
# Unbalanced parenthesis: sqlglot raises ParseError.
PARSE_ERROR_SQL = """select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status
from {{ source('billing', 'invoices') }}
where (INVOICE_STATUS = 'open'
"""


def _diff(original: str, patched: str) -> ParsedArtifactDiff:
    return parsed_diff(
        original_sql=original,
        patched_sql=patched,
        original_files=((ACCEPTED_ARTIFACT_PATH, original, "MODEL_SQL"),),
        patched_path=ACCEPTED_ARTIFACT_PATH,
        from_column=FROM_COLUMN,
        to_column=TO_COLUMN,
    )


def _rename(sql: str) -> str:
    return replace_column_reference(sql, FROM_COLUMN, TO_COLUMN)


def test_valid_rename_is_still_accepted() -> None:
    assert not _diff(VALID_SQL, _rename(VALID_SQL)).broader_than_allowed


@pytest.mark.parametrize(
    "broken",
    [TOKENIZER_ERROR_SQL, DOLLAR_TOKEN_SQL, PARSE_ERROR_SQL],
    ids=["unterminated_string", "dollar_token", "unbalanced_paren"],
)
def test_unparseable_patch_is_rejected(broken: str) -> None:
    diff = _diff(VALID_SQL, _rename(broken))
    assert diff.broader_than_allowed
    assert diff.other_sql_changed


@pytest.mark.parametrize(
    "broken",
    [TOKENIZER_ERROR_SQL, DOLLAR_TOKEN_SQL, PARSE_ERROR_SQL],
    ids=["unterminated_string", "dollar_token", "unbalanced_paren"],
)
def test_unparseable_original_with_a_textual_rename_is_rejected(broken: str) -> None:
    diff = _diff(broken, _rename(broken))
    assert diff.broader_than_allowed
    assert diff.other_sql_changed
