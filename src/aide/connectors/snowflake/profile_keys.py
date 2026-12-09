"""Candidate-key, duplicate-group and row-budget rules shared by the Snowflake connectors.

A column is a candidate key only when it is exactly unique and has no nulls over every row of
the table (audit F-L6). A sample can show that a column is not a key but never that it is
one, so a sampled profile reports no candidate keys. A column that is almost unique (a near
key) is where duplicate groups are counted.
"""

from __future__ import annotations

from aide.capabilities.io import Budget, CandidateKey

NEAR_KEY_UNIQUENESS = 0.99


def profile_row_limit(row_count: int, budget: Budget, sample_fraction: float | None) -> int:
    """Rows ``profile_dataset`` may read: the budget cap and any requested sample fraction."""
    limit = min(row_count, budget.max_rows)
    if sample_fraction is not None and sample_fraction < 1:
        limit = min(limit, max(1, int(row_count * sample_fraction)))
    return limit


def exact_candidate_key(
    name: str, *, rows: int, null_count: int, distinct_count: int, sampled: bool
) -> CandidateKey | None:
    if sampled:
        return None
    if rows > 0 and null_count == 0 and distinct_count == rows:
        return CandidateKey(columns=(name,), uniqueness_ratio=1.0)
    return None


def is_near_key(*, rows: int, null_count: int, distinct_count: int) -> bool:
    if rows <= 0 or null_count != 0 or distinct_count >= rows:
        return False
    return distinct_count / rows >= NEAR_KEY_UNIQUENESS


__all__ = [
    "NEAR_KEY_UNIQUENESS",
    "exact_candidate_key",
    "is_near_key",
    "profile_row_limit",
]
