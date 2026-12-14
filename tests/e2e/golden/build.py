"""Derive the golden dataset's generated files from its hand-written sources.

Hand-written (the source of truth, edit these by hand):
  vantara/fixtures/tiny/v1/csv/**.csv   twelve Vantara source tables
  sources/invoice_feed.csv              the multi-format intake feed

Derived (rewrite with ``uv run python -m tests.e2e.golden.build``):
  vantara/fixtures/tiny/v2/csv/**.csv   v1 with INVOICE_STATUS renamed to STATUS
  vantara/fixtures/tiny/manifest.json   per-CSV SHA-256 pins
  sources/invoice_feed.json             the feed as JSON (numbers stay JSON numbers)
  sources/invoice_feed.parquet          the feed as Parquet (all columns as text)
  sources/invoice_feed.sql              the feed as a DDL + INSERT script

``tests/e2e/test_golden_dataset.py`` fails when a derived file is stale.
"""

from __future__ import annotations

import csv
import hashlib
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import duckdb

GOLDEN = Path(__file__).resolve().parent
PACKAGE = GOLDEN / "vantara"
TINY = PACKAGE / "fixtures" / "tiny"
SOURCES = GOLDEN / "sources"
FEED_CSV = SOURCES / "invoice_feed.csv"
FEED_COLUMNS = (
    "INVOICE_ID",
    "CUSTOMER_ID",
    "CURRENCY",
    "ISSUE_DATE",
    "TOTAL_AMOUNT",
    "BILLING_EMAIL",
    "NOTES",
)
_NUMERIC_FEED_COLUMNS = frozenset({"INVOICE_ID", "CUSTOMER_ID", "TOTAL_AMOUNT"})


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def v2_text(v1_path: Path) -> str:
    text = v1_path.read_text(encoding="utf-8")
    if v1_path.parent.name == "billing" and v1_path.name == "invoices.csv":
        header, _, body = text.partition("\n")
        text = header.replace("INVOICE_STATUS", "STATUS") + "\n" + body
    return text


def manifest_text() -> str:
    hashes: dict[str, dict[str, str]] = {}
    counts: dict[str, int] = {}
    for version in ("v1", "v2"):
        root = TINY / version / "csv"
        hashes[version] = {
            path.relative_to(root).as_posix(): sha256_file(path)
            for path in sorted(root.rglob("*.csv"))
        }
    for path in sorted((TINY / "v1" / "csv").rglob("*.csv")):
        with path.open(encoding="utf-8", newline="") as handle:
            counts[f"{path.parent.name}.{path.stem}"] = sum(1 for _ in csv.reader(handle)) - 1
    payload = {
        "file_hashes": {"csv": hashes},
        "profile": "golden",
        "schema_drift": {"v1_status_column": "INVOICE_STATUS", "v2_status_column": "STATUS"},
        "table_row_counts": counts,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def feed_rows() -> list[dict[str, str]]:
    with FEED_CSV.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _json_value(column: str, raw: str) -> str:
    """Render one feed cell as JSON text, keeping numbers as written in the CSV."""
    if raw == "":
        return "null"
    if column in _NUMERIC_FEED_COLUMNS:
        try:
            Decimal(raw)
        except InvalidOperation:
            return json.dumps(raw)  # planted type drift: a string where the feed has numbers
        return raw
    return json.dumps(raw, ensure_ascii=False)


def feed_json_text() -> str:
    objects = [
        "  {"
        + ", ".join(f'"{column}": {_json_value(column, row[column])}' for column in FEED_COLUMNS)
        + "}"
        for row in feed_rows()
    ]
    return "[\n" + ",\n".join(objects) + "\n]\n"


def _sql_literal(raw: str) -> str:
    if raw == "":
        return "NULL"
    return "'" + raw.replace("'", "''") + "'"


def feed_sql_text() -> str:
    columns = ", ".join(f"{column} VARCHAR" for column in FEED_COLUMNS)
    values = ",\n".join(
        "  (" + ", ".join(_sql_literal(row[column]) for column in FEED_COLUMNS) + ")"
        for row in feed_rows()
    )
    return (
        "-- Golden intake feed as a SQL source. Derived from invoice_feed.csv by build.py.\n"
        f"CREATE TABLE invoice_feed ({columns});\n"
        f"INSERT INTO invoice_feed VALUES\n{values};\n"
    )


def write_feed_parquet(target: Path) -> None:
    conn = duckdb.connect()
    try:
        conn.execute(
            "CREATE TABLE feed AS SELECT * FROM read_csv(?, header = true, all_varchar = true)",
            [str(FEED_CSV)],
        )
        conn.execute(f"COPY feed TO '{target}' (FORMAT parquet)")
    finally:
        conn.close()


def build() -> None:
    for v1_path in sorted((TINY / "v1" / "csv").rglob("*.csv")):
        v2_path = TINY / "v2" / v1_path.relative_to(TINY / "v1")
        v2_path.parent.mkdir(parents=True, exist_ok=True)
        v2_path.write_text(v2_text(v1_path), encoding="utf-8")
    (TINY / "manifest.json").write_text(manifest_text(), encoding="utf-8")
    (SOURCES / "invoice_feed.json").write_text(feed_json_text(), encoding="utf-8")
    (SOURCES / "invoice_feed.sql").write_text(feed_sql_text(), encoding="utf-8")
    write_feed_parquet(SOURCES / "invoice_feed.parquet")


if __name__ == "__main__":
    build()
