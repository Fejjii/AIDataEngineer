# ruff: noqa  -- audit harness (Phase 1), not product code
"""Build the generated customer-revenue mart from a scenario's CSVs and compare to control.

Re-uses the repo's own test builder (tests/unit/quality/test_business_correctness._build)
and the repo's independent fixture oracle, with fixture paths redirected to the scenario.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent if (HERE.parent / "src" / "aide").is_dir() else HERE.parent / "repo"
sys.path.insert(0, str(REPO))
os.chdir(REPO)

import aide.quality.business_oracle as oracle  # noqa: E402
from aide.modelling.constants import REQUIRED_DEMO_MODELS  # noqa: E402
from aide.quality.interview import evaluate_interview_quality  # noqa: E402
import tests.unit.quality.test_business_correctness as t  # noqa: E402

VERSION = "v2"
SQL = """SELECT count(*), round(sum(invoiced_amount),2), round(sum(paid_amount),2),
round(sum(refunded_amount),2) FROM "AIDE_DEV"."mart_customer_revenue_daily" """


def build(scenario: str):  # type: ignore[no-untyped-def]
    pkg = HERE / "out" / "pkgroot" / scenario
    (pkg / "fixtures").mkdir(parents=True, exist_ok=True)
    link = pkg / "fixtures" / "tiny"
    if not link.exists():
        link.symlink_to(HERE / "out" / "fixtures" / scenario)
    oracle.PACKAGE_ROOT = pkg
    orig_path = t.Path

    class P(type(Path())):  # redirect the test's relative fixture root
        def __new__(cls, *a):  # type: ignore[no-untyped-def]
            if a and a[0] == "synthetic/vantara/fixtures/tiny":
                return orig_path(link)
            return orig_path(*a)

    t.Path = P  # type: ignore[assignment]
    try:
        conn = t._build(VERSION, "UTC")
    finally:
        t.Path = orig_path
    return conn


for sc in sys.argv[1:]:
    try:
        conn = build(sc)
    except Exception as exc:
        print(sc, "BUILD_ERROR", type(exc).__name__, str(exc).splitlines()[0][:160])
        continue
    mart = conn.execute(SQL).fetchone()
    lines = conn.execute(
        "SELECT count(*), count(DISTINCT invoice_line_id), "
        'count(*) FILTER (WHERE amount IS NULL) FROM "AIDE_DEV"."fct_invoice_line"'
    ).fetchone()
    q = evaluate_interview_quality(conn.execute, required_models=REQUIRED_DEMO_MODELS)
    failed = [c.check_id for c in q.checks if not c.passed]
    try:
        exp = oracle.expect_business_correctness(VERSION)
        o_inv = round(sum(float(r.invoiced_amount) for r in exp.mart_rows), 2)
        o_paid = round(sum(float(r.paid_amount) for r in exp.mart_rows), 2)
        orc = f"oracle_rows={len(exp.mart_rows)} oracle_invoiced={o_inv} oracle_paid={o_paid}"
    except Exception as exc:
        orc = f"ORACLE_ERROR {type(exc).__name__}: {str(exc)[:120]}"
    print(
        f"{sc}: mart_rows={mart[0]} invoiced={mart[1]} paid={mart[2]} refunded={mart[3]} | "
        f"fct_lines={lines[0]} distinct_line_ids={lines[1]} null_amount_lines={lines[2]} | "
        f"quality_passed={q.passed} checks={len(q.checks)} failed={failed} | {orc}"
    )
