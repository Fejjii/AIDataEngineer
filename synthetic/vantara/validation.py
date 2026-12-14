"""Validate pinned fixture CSVs against their declared schema before any load.

Failures raise :class:`SourceDataInvalidError` with a classified failure class and
a message that names the file, column and row only. Cell values are never echoed.
"""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Callable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from aide.domain.failures import FailureClass


class DeclaredColumn(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def duckdb_type(self) -> str: ...


class SourceDataInvalidError(ValueError):
    """A pinned source file is empty, has the wrong header, or holds untyped values."""

    failure_class = FailureClass.SOURCE_DATA_INVALID

    def __init__(self, path: Path, reason: str) -> None:
        self.file_name = path.name
        self.reason = reason
        super().__init__(f"{FailureClass.SOURCE_DATA_INVALID.value}: {path.name}: {reason}")


_BOOLEAN_TOKENS = frozenset({"true", "false", "t", "f", "1", "0", "yes", "no", "y", "n"})


def _parse_boolean(value: str) -> object:
    if value.strip().lower() not in _BOOLEAN_TOKENS:
        raise ValueError("not a boolean")
    return value


# Extended ISO 8601 only. Python's fromisoformat also accepts the basic form (20250326,
# 20260109T162117), which DuckDB then rejects with an error that echoes the CSV line.
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_TIMESTAMP_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})?)?"
)


def _parse_date(value: str) -> object:
    if not _ISO_DATE_RE.fullmatch(value.strip()):
        raise ValueError("not an extended ISO date")
    return date.fromisoformat(value.strip())


def _parse_timestamp(value: str) -> object:
    if not _ISO_TIMESTAMP_RE.fullmatch(value.strip()):
        raise ValueError("not an extended ISO timestamp")
    return datetime.fromisoformat(value.strip())


# Plain ASCII literals only. Python's int() and float() also accept 1_000, and float()
# accepts nan, inf and Infinity and turns 1e400 into inf; none of them is a source number.
_INTEGER_RE = re.compile(r"[+-]?[0-9]+")
_DOUBLE_RE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _parse_integer(value: str) -> object:
    if not _INTEGER_RE.fullmatch(value.strip()):
        raise ValueError("not a plain integer")
    return int(value)


def _parse_double(value: str) -> object:
    if not _DOUBLE_RE.fullmatch(value.strip()):
        raise ValueError("not a plain decimal number")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("not a finite number")
    return parsed


_PARSERS: dict[str, Callable[[str], object]] = {
    "DOUBLE": _parse_double,
    "INTEGER": _parse_integer,
    "BIGINT": _parse_integer,
    "BOOLEAN": _parse_boolean,
    "DATE": _parse_date,
    "TIMESTAMP": _parse_timestamp,
}


def read_header(path: Path) -> tuple[str, ...]:
    """Return the CSV header parsed with the ``csv`` module (quotes honoured)."""
    if not path.is_file():
        raise SourceDataInvalidError(path, "file is missing")
    if path.stat().st_size == 0:
        raise SourceDataInvalidError(path, "file is empty (zero bytes)")
    with path.open(encoding="utf-8", newline="") as handle:
        header = next(csv.reader(handle), None)
    if not header:
        raise SourceDataInvalidError(path, "header row is missing")
    return tuple(part.strip() for part in header)


def validate_source_csv(path: Path, columns: Sequence[DeclaredColumn]) -> int:
    """Validate ``path`` against ``columns`` and return the number of data rows."""
    header = read_header(path)
    expected = tuple(column.name for column in columns)
    if header != expected:
        raise SourceDataInvalidError(
            path,
            f"header does not match the declared schema "
            f"(expected {len(expected)} columns {list(expected)}, got {list(header)})",
        )
    typed = [
        (index, column.name, _PARSERS[column.duckdb_type])
        for index, column in enumerate(columns)
        if column.duckdb_type in _PARSERS
    ]
    rows = 0
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        for line_number, row in enumerate(reader, start=2):
            if not row:
                continue
            rows += 1
            if len(row) != len(expected):
                raise SourceDataInvalidError(
                    path, f"row {line_number} has {len(row)} fields, expected {len(expected)}"
                )
            for index, name, parse in typed:
                value = row[index]
                if not value.strip():
                    continue
                try:
                    parse(value)
                except ValueError:
                    raise SourceDataInvalidError(
                        path, f"column {name} row {line_number} is not a valid value"
                    ) from None
    return rows


__all__ = [
    "DeclaredColumn",
    "SourceDataInvalidError",
    "read_header",
    "validate_source_csv",
]
