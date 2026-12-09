"""Audit F-M6: the bounded repair rewrites column references only.

The rewrite and its validator must leave string literals, comments and aliases alone, and a
valid rename must be accepted however many times the column is referenced.
"""

from __future__ import annotations

import re

import pytest

from aide.domain.repair import ACCEPTED_ARTIFACT_PATH, ParsedArtifactDiff
from aide.repair.diff import parsed_diff, replace_column_reference

FROM_COLUMN = "INVOICE_STATUS"
TO_COLUMN = "STATUS"

LITERAL_SQL = """{{ config(materialized='view') }}
select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status,
  'INVOICE_STATUS' as label
from {{ source('billing', 'invoices') }}
"""

MULTI_REFERENCE_SQL = """{{ config(materialized='view') }}
select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status,
  upper(INVOICE_STATUS) as invoice_status_upper
from {{ source('billing', 'invoices') }}
"""

COMMENT_SQL = """{{ config(materialized='view') }}
-- INVOICE_STATUS was renamed upstream
select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as invoice_status /* INVOICE_STATUS */
  {# INVOICE_STATUS #}
from {{ source('billing', 'invoices') }}
"""

SAME_CASE_ALIAS_SQL = """select
  INVOICE_ID as invoice_id,
  INVOICE_STATUS as INVOICE_STATUS
from {{ source('billing', 'invoices') }}
"""


def _regex_rewrite(sql: str) -> str:
    """The pre-fix rewrite: every whole-word match, including literals and comments."""
    return re.sub(rf"\b{FROM_COLUMN}\b", TO_COLUMN, sql)


def _diff(original: str, patched: str) -> ParsedArtifactDiff:
    return parsed_diff(
        original_sql=original,
        patched_sql=patched,
        original_files=((ACCEPTED_ARTIFACT_PATH, original, "MODEL_SQL"),),
        patched_path=ACCEPTED_ARTIFACT_PATH,
        from_column=FROM_COLUMN,
        to_column=TO_COLUMN,
    )


def test_rewrite_leaves_string_literals_unchanged() -> None:
    patched = replace_column_reference(LITERAL_SQL, FROM_COLUMN, TO_COLUMN)
    assert "'INVOICE_STATUS' as label" in patched
    assert "STATUS as invoice_status" in patched
    assert "  INVOICE_STATUS as invoice_status" not in patched


def test_validator_blocks_a_rewrite_that_changes_a_literal() -> None:
    patched = _regex_rewrite(LITERAL_SQL)
    assert "'STATUS' as label" in patched
    diff = _diff(LITERAL_SQL, patched)
    assert diff.other_sql_changed
    assert diff.broader_than_allowed


def test_validator_accepts_the_literal_preserving_rewrite() -> None:
    patched = replace_column_reference(LITERAL_SQL, FROM_COLUMN, TO_COLUMN)
    diff = _diff(LITERAL_SQL, patched)
    assert diff.column_reference_replacements == ((FROM_COLUMN, TO_COLUMN),)
    assert not diff.broader_than_allowed


def test_multi_reference_rename_is_accepted() -> None:
    patched = replace_column_reference(MULTI_REFERENCE_SQL, FROM_COLUMN, TO_COLUMN)
    assert "upper(STATUS)" in patched
    assert FROM_COLUMN not in patched
    diff = _diff(MULTI_REFERENCE_SQL, patched)
    assert diff.column_reference_replacements == ((FROM_COLUMN, TO_COLUMN),)
    assert not diff.other_sql_changed
    assert not diff.broader_than_allowed


def test_partial_multi_reference_rename_is_blocked() -> None:
    patched = MULTI_REFERENCE_SQL.replace(
        "INVOICE_STATUS as invoice_status", "STATUS as invoice_status"
    )
    diff = _diff(MULTI_REFERENCE_SQL, patched)
    assert diff.broader_than_allowed


def test_rewrite_leaves_comments_unchanged() -> None:
    patched = replace_column_reference(COMMENT_SQL, FROM_COLUMN, TO_COLUMN)
    assert "-- INVOICE_STATUS was renamed upstream" in patched
    assert "/* INVOICE_STATUS */" in patched
    assert "{# INVOICE_STATUS #}" in patched
    assert "STATUS as invoice_status" in patched
    assert not _diff(COMMENT_SQL, patched).broader_than_allowed


@pytest.mark.parametrize(
    "patched",
    [
        pytest.param(_regex_rewrite(COMMENT_SQL), id="all-comments"),
        pytest.param(
            replace_column_reference(COMMENT_SQL, FROM_COLUMN, TO_COLUMN).replace(
                "{# INVOICE_STATUS #}", "{# STATUS #}"
            ),
            id="jinja-comment",
        ),
    ],
)
def test_validator_blocks_a_rewrite_that_changes_a_comment(patched: str) -> None:
    assert _diff(COMMENT_SQL, patched).broader_than_allowed


def test_rewrite_keeps_an_alias_that_matches_the_column() -> None:
    patched = replace_column_reference(SAME_CASE_ALIAS_SQL, FROM_COLUMN, TO_COLUMN)
    assert "STATUS as INVOICE_STATUS" in patched
    diff = _diff(SAME_CASE_ALIAS_SQL, patched)
    assert not diff.grain_changed
    assert not diff.broader_than_allowed
