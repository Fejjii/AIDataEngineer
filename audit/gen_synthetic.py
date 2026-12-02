# ruff: noqa  -- audit harness (Phase 1), not product code
"""Generate small synthetic edge-case datasets for the Data Pilot AI audit.

All data is fabricated (no real personal data). Outputs:
  out/generic/   CSV, JSON, Parquet, SQLite files with edge cases
  out/fixtures/<scenario>/  mutated copies of the committed Vantara tiny fixture tree
"""

from __future__ import annotations

import csv
import json
import random
import shutil
import sqlite3
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
REPO = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else (ROOT.parent if (ROOT.parent / "src" / "aide").is_dir() else ROOT.parent / "repo")
)
SRC_FIX = REPO / "synthetic" / "vantara" / "fixtures" / "tiny"

rng = random.Random(1234)

GENERIC_ROWS = [
    {"ORDER_ID": 1, "CUSTOMER_ID": 10, "ORDER_TS": "2026-01-01 00:00:00", "AMOUNT": 10.5},
    {"ORDER_ID": 2, "CUSTOMER_ID": None, "ORDER_TS": None, "AMOUNT": None},  # nulls
    {
        "ORDER_ID": 2,
        "CUSTOMER_ID": 11,
        "ORDER_TS": "2026-01-02 00:00:00",
        "AMOUNT": 20.0,
    },  # dup key
    {"ORDER_ID": 3, "CUSTOMER_ID": 12, "ORDER_TS": "not-a-date", "AMOUNT": "abc"},  # bad types
    {"ORDER_ID": 4, "CUSTOMER_ID": 13, "ORDER_TS": "2026-01-04 00:00:00", "AMOUNT": -0.0},
    {"ORDER_ID": 5, "CUSTOMER_ID": 14, "ORDER_TS": "2026-01-05 00:00:00", "AMOUNT": 1e308},
]
UNICODE_NAMES = [
    "Zoë Ünïcødé GmbH",
    "東京データ株式会社",
    'שלום בע"מ',
    "Ålesund, AS",
    "emoji 🚀 Ltd",
    'O\'Brien "Quoted"',
]


def write_generic() -> None:
    g = OUT / "generic"
    g.mkdir(parents=True, exist_ok=True)
    cols = list(GENERIC_ROWS[0])
    with (g / "orders_edge.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in GENERIC_ROWS:
            w.writerow({k: ("" if v is None else v) for k, v in r.items()})
    (g / "empty_zero_bytes.csv").write_bytes(b"")
    (g / "header_only.csv").write_text(",".join(cols) + "\n", encoding="utf-8")
    with (g / "customers_unicode.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["CUSTOMER_ID", "CUSTOMER_NAME", "SEGMENT"])
        for i, n in enumerate(UNICODE_NAMES):
            w.writerow([100 + i, n, "SMB" if i % 2 else None])
    (g / "orders_edge.json").write_text(
        json.dumps(GENERIC_ROWS, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (g / "empty.json").write_text("[]", encoding="utf-8")
    con = duckdb.connect()
    con.execute(
        f"CREATE TABLE t AS SELECT * FROM read_csv_auto('{g / 'orders_edge.csv'}', ALL_VARCHAR=TRUE)"
    )
    con.execute(f"COPY t TO '{g / 'orders_edge.parquet'}' (FORMAT PARQUET)")
    # large-ish: 300k rows, 5% null amounts, 1% duplicate ids
    con.execute(
        "CREATE TABLE big AS SELECT (CASE WHEN i % 100 = 0 THEN i - 1 ELSE i END)::BIGINT AS ORDER_ID, "
        "(i % 5000)::BIGINT AS CUSTOMER_ID, TIMESTAMP '2026-01-01' + INTERVAL (i % 365) DAY AS ORDER_TS, "
        "CASE WHEN i % 20 = 0 THEN NULL ELSE round(random()*1000, 2) END AS AMOUNT FROM range(300000) r(i)"
    )
    con.execute(f"COPY big TO '{g / 'orders_large.parquet'}' (FORMAT PARQUET)")
    con.execute(f"COPY big TO '{g / 'orders_large.csv'}' (HEADER)")
    sq = g / "orders_edge.sqlite"
    sq.unlink(missing_ok=True)
    s = sqlite3.connect(sq)
    s.execute("CREATE TABLE ORDERS (ORDER_ID INTEGER, CUSTOMER_ID INTEGER, ORDER_TS TEXT, AMOUNT)")
    s.executemany("INSERT INTO ORDERS VALUES (?,?,?,?)", [tuple(r.values()) for r in GENERIC_ROWS])
    s.execute("CREATE TABLE CUSTOMERS (CUSTOMER_ID INTEGER, CUSTOMER_NAME TEXT, SEGMENT TEXT)")
    s.executemany(
        "INSERT INTO CUSTOMERS VALUES (?,?,?)",
        [(100 + i, n, None) for i, n in enumerate(UNICODE_NAMES)],
    )
    s.commit()
    s.close()


def _rows(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        r = list(csv.reader(fh))
    return r[0], r[1:]


def _write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def scenario(name: str, mutate) -> None:  # type: ignore[no-untyped-def]
    dst = OUT / "fixtures" / name
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC_FIX, dst)
    for v in ("v1", "v2"):
        mutate(dst / v / "csv")


def m_none(_c: Path) -> None:
    pass


def m_dup_invoices(c: Path) -> None:
    p = c / "billing" / "invoices.csv"
    h, rows = _rows(p)
    _write(p, h, rows + rows[:50])  # 50 exact duplicate invoice rows


def m_null_amounts(c: Path) -> None:
    p = c / "billing" / "invoice_lines.csv"
    h, rows = _rows(p)
    idx = [i for i, col in enumerate(h) if "AMOUNT" in col.upper()]
    for r in rows[::10]:
        for i in idx:
            r[i] = ""
    _write(p, h, rows)


def m_bad_types(c: Path) -> None:
    p = c / "billing" / "invoices.csv"
    h, rows = _rows(p)
    i = h.index("TOTAL_AMOUNT")
    rows[0][i] = "abc"
    rows[1][i] = "1,234.00"
    _write(p, h, rows)


def m_unicode(c: Path) -> None:
    p = c / "billing" / "customers.csv"
    h, rows = _rows(p)
    name_cols = [i for i, col in enumerate(h) if "NAME" in col.upper()]
    for k, r in enumerate(rows):
        for i in name_cols:
            r[i] = UNICODE_NAMES[k % len(UNICODE_NAMES)]
    _write(p, h, rows)


def m_header_only(c: Path) -> None:
    p = c / "payments" / "payments.csv"
    h, _rows_ = _rows(p)
    _write(p, h, [])


def m_zero_bytes(c: Path) -> None:
    (c / "payments" / "refunds.csv").write_bytes(b"")


def m_negative_payments(c: Path) -> None:
    p = c / "payments" / "payments.csv"
    h, rows = _rows(p)
    i = [k for k, col in enumerate(h) if col.upper() == "AMOUNT"][0]
    for r in rows[::7]:
        r[i] = str(-abs(float(r[i] or 0)) * 1000)
    _write(p, h, rows)


def m_large(c: Path) -> None:
    p = c / "billing" / "invoice_lines.csv"
    h, rows = _rows(p)
    id_i = 0
    out = list(rows)
    base = max(int(r[id_i]) for r in rows)
    for k in range(1, 5):  # ~5x rows, new unique line ids
        for r in rows:
            nr = list(r)
            nr[id_i] = str(int(r[id_i]) + base * k)
            out.append(nr)
    _write(p, h, out)


SCENARIOS = {
    "S0_control": m_none,
    "S1_duplicate_invoices": m_dup_invoices,
    "S2_null_line_amounts": m_null_amounts,
    "S3_bad_types_total_amount": m_bad_types,
    "S4_unicode_customer_names": m_unicode,
    "S5_header_only_payments": m_header_only,
    "S6_zero_byte_refunds": m_zero_bytes,
    "S7_negative_payment_amounts": m_negative_payments,
    "S8_large_invoice_lines_5x": m_large,
}

if __name__ == "__main__":
    write_generic()
    for n, fn in SCENARIOS.items():
        scenario(n, fn)
    for p in sorted(OUT.rglob("*")):
        if p.is_file() and "fixtures" not in p.parts:
            print(p.relative_to(OUT), p.stat().st_size)
    print("scenarios:", ", ".join(SCENARIOS))
