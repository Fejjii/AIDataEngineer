"""End-to-end runs of the offline Interview pipeline on the golden dataset.

Each test runs the real stack (fixture ingestion, profiling, Digital Twin, governed
gateway, dbt generation and execution, dbt tests, quality checks, schema-drift
repair, Verifier, PostgreSQL persistence) and asserts hand-computed results from
``tests/e2e/golden/expected.json``.

Tests marked ``xfail(strict=True)`` assert the behaviour a Phase 2 fix delivers.
They fail on main today. When the fix lands they pass, strict xfail turns that
into a failure, and the marker must be removed in the same change.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.e2e.golden_support import (
    EXPECTED,
    GoldenRun,
    copy_golden,
    customer_sk,
    plant,
    redirect,
    run_golden,
)
from tests.integration.conftest import database_engine as database_engine
from tests.integration.conftest import migrated_database as migrated_database
from tests.integration.conftest import session_factory as session_factory

from aide.app.benchmarking.evidence import validate_persisted_evidence
from aide.connectors.snowflake.namespace import workflow_short_id
from aide.domain.failures import FailureClass
from aide.domain.verification import VerifierVerdict

pytestmark = [pytest.mark.e2e_golden, pytest.mark.asyncio]

Edit = list[dict[str, str]]


def _expected_mart() -> list[tuple[str, str, str, Decimal, Decimal, Decimal, Decimal]]:
    rows = [
        (customer_sk(cid), day, cur, *(Decimal(value) for value in amounts))
        for cid, day, cur, *amounts in EXPECTED["mart_rows"]
    ]
    return sorted(rows)


def _totals(run: GoldenRun) -> dict[str, str]:
    row = run.dbt._conn.execute(
        "SELECT cast(sum(invoiced_amount) AS decimal(18, 2)), "
        "cast(sum(paid_amount) AS decimal(18, 2)), "
        "cast(sum(refunded_amount) AS decimal(18, 2)) "
        'FROM "AIDE_DEV"."mart_customer_revenue_daily"'
    ).fetchone()
    assert row is not None
    return {"invoiced": str(row[0]), "paid": str(row[1]), "refunded": str(row[2])}


def _caught(run: GoldenRun) -> bool:
    """A planted issue is caught when some gate fails and the Verifier does not PASS."""
    result = run.result
    quality_passed = result.quality is not None and result.quality.passed
    verified = result.verifier is not None and result.verifier.verdict is VerifierVerdict.PASS
    return not (result.tests_ok and quality_passed) and not verified


async def test_golden_run_produces_the_hand_computed_mart(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redirect(monkeypatch)
    run = await run_golden(session_factory, tmp_path / "work")
    result = run.result

    # Workflow: one schema drift, one bounded repair, revalidation, Verifier PASS.
    assert not result.failed and not result.blocked and not result.parked, (
        result.fail_reason,
        result.block_reason,
        result.park_reason,
    )
    assert result.failure_class is FailureClass.SCHEMA_MISMATCH
    assert result.repair_stage == "post_validate"
    assert result.workflow_states[-5:] == [
        "EXECUTION",
        "VALIDATION",
        "REPAIR",
        "EXECUTION",
        "VALIDATION",
    ]
    assert result.parse_ok and result.compile_ok and result.execute_ok and result.tests_ok
    assert result.verifier is not None and result.verifier.verdict is VerifierVerdict.PASS

    # Ingestion: every selected source landed in the workflow DEV schema, row for row.
    short = workflow_short_id(result.workflow_id)
    for key, rows in EXPECTED["source_row_counts"].items():
        if key in {"crm.opportunities", "support.tickets"}:
            continue  # profiled for the Twin only, never loaded into DEV
        schema, table = (part.upper() for part in key.split("."))
        assert run.scalar(f'SELECT count(*) FROM "{short}_{schema}"."{table}"') == rows, key

    # Transformation: model row counts and the mart, row by row.
    for model, rows in EXPECTED["model_row_counts"].items():
        assert run.scalar(f'SELECT count(*) FROM "AIDE_DEV"."{model}"') == rows, model
    assert run.mart() == _expected_mart()

    # Validation: every dbt test and quality check passed on clean data.
    assert result.quality is not None and result.quality.passed
    assert run.quality_failed == ()
    assert result.quality.row_count == len(EXPECTED["mart_rows"])

    # Deduplication and identity rules the mart depends on.
    survivors = run.dbt._conn.execute(
        'SELECT cast(payment_id AS varchar) FROM "AIDE_DEV"."int_payments_deduplicated" '
        "ORDER BY payment_id"
    ).fetchall()
    assert [row[0] for row in survivors] == EXPECTED["dedup"]["surviving_payment_ids"]
    accounts = run.dbt._conn.execute(
        'SELECT account_id FROM "AIDE_DEV"."int_customer_deduplicated" ORDER BY 1'
    ).fetchall()
    assert [str(row[0]) for row in accounts] == EXPECTED["dedup"]["surviving_account_ids"]

    # Currency totals, no FX conversion ("€" folds into EUR).
    by_currency = run.dbt._conn.execute(
        "SELECT currency, "
        + ", ".join(
            f"cast(sum({col}) AS decimal(18, 2))"
            for col in ("invoiced_amount", "paid_amount", "refunded_amount", "net_paid_amount")
        )
        + ' FROM "AIDE_DEV"."mart_customer_revenue_daily" GROUP BY 1 ORDER BY 1'
    ).fetchall()
    assert {row[0]: [str(value) for value in row[1:]] for row in by_currency} == EXPECTED[
        "currency_totals"
    ]

    # Storage: the evidence persisted in PostgreSQL is complete and matches the claim.
    completeness, digest = await validate_persisted_evidence(
        session_factory,
        result.workflow_id,
        claimed_bundle_sha256=result.extra.get("evidence_bundle_sha256"),
    )
    assert completeness.completeness_pct == 100
    assert digest == result.extra.get("evidence_bundle_sha256")
    async with session_factory() as session:
        repairs = await session.scalar(
            text("SELECT count(*) FROM repair_events WHERE workflow_id = :w"),
            {"w": result.workflow_id},
        )
        intents = await session.scalar(
            text("SELECT count(*) FROM gateway_dispatch_intents WHERE workflow_id = :w"),
            {"w": result.workflow_id},
        )
    assert repairs is not None and repairs >= 1
    assert intents is not None and intents > 0


async def test_golden_run_persists_no_raw_contact_pii(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redirect(monkeypatch)
    run = await run_golden(session_factory, tmp_path / "work")
    assert run.result.verifier is not None

    raw_values = (
        "ada.example@acme.example",
        "bo.sample@borealis.example",
        "cy.placeholder@example.org",
        "+1-555-0101",
        "+49-555-0102",
    )
    async with session_factory() as session:
        tables = (
            await session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' "
                    "AND table_name <> 'alembic_version'"
                )
            )
        ).scalars()
        leaks: dict[str, int] = {}
        for table in tables:
            for value in raw_values:
                hits = await session.scalar(
                    text(f'SELECT count(*) FROM "{table}" t WHERE t::text LIKE :v'),
                    {"v": f"%{value}%"},
                )
                if hits:
                    leaks[f"{table}:{value}"] = int(hits)
    assert leaks == {}
    # Staging masks contact PII before any model reads it.
    emails = run.dbt._conn.execute(
        'SELECT DISTINCT email, phone FROM "AIDE_DEV"."stg_crm__contacts"'
    ).fetchall()
    assert emails == [("***", "***")]


async def test_planted_duplicate_header_inflates_revenue_on_main(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Documents the F-H1 blast radius on the golden data, independent of the fix."""
    package, tiny = copy_golden(tmp_path)
    plant(tiny, "billing/invoices.csv", lambda rows: [*rows, dict(rows[0])])
    redirect(monkeypatch, package)
    run = await run_golden(session_factory, tmp_path / "work")
    if run.result.execute_ok and run.scalar(
        "SELECT count(*) FROM information_schema.tables "
        "WHERE table_name = 'mart_customer_revenue_daily'"
    ):
        planted = EXPECTED["planted"]["P1_duplicate_invoice_header"]
        fct_rows = run.scalar('SELECT count(*) FROM "AIDE_DEV"."fct_invoice_line"')
        if fct_rows == planted["fct_invoice_line_rows_on_main"]:
            assert _totals(run) == planted["silent_totals_on_main"]
            return
    pytest.skip("headers are deduplicated before the fact table; nothing inflates")


@pytest.mark.xfail(strict=True, reason="F-H1: duplicate invoice headers pass every gate")
async def test_planted_duplicate_invoice_header_is_caught(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package, tiny = copy_golden(tmp_path)
    plant(tiny, "billing/invoices.csv", lambda rows: [*rows, dict(rows[0])])
    redirect(monkeypatch, package)
    run = await run_golden(session_factory, tmp_path / "work")
    assert _caught(run), (_totals(run), run.quality_failed)


def _null_line_1004(rows: Edit) -> Edit:
    return [{**row, "AMOUNT": ""} if row["INVOICE_LINE_ID"] == "1004" else row for row in rows]


def _negative_payment_5(rows: Edit) -> Edit:
    return [{**row, "AMOUNT": "-75.50"} if row["PAYMENT_ID"] == "5" else row for row in rows]


@pytest.mark.parametrize(
    ("relative", "edit", "key"),
    [
        ("billing/invoice_lines.csv", _null_line_1004, "P2_null_line_amount"),
        ("payments/payments.csv", _negative_payment_5, "P3_negative_payment"),
    ],
    ids=["P2_null_line_amount", "P3_negative_payment"],
)
async def test_planted_bad_money_is_silent_on_main(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    relative: str,
    edit: object,
    key: str,
) -> None:
    """Documents the F-M1/F-M2 effect: the totals move by exactly the planted amount."""
    package, tiny = copy_golden(tmp_path)
    plant(tiny, relative, edit)
    redirect(monkeypatch, package)
    run = await run_golden(session_factory, tmp_path / "work")
    if not run.result.execute_ok:
        pytest.skip("the planted value is rejected before the mart is built")
    assert _totals(run) == EXPECTED["planted"][key]["silent_totals_on_main"]


@pytest.mark.parametrize(
    ("relative", "edit"),
    [
        pytest.param(
            "billing/invoice_lines.csv",
            _null_line_1004,
            id="P2_null_line_amount",
            marks=pytest.mark.xfail(strict=True, reason="F-M1: null line amounts pass"),
        ),
        pytest.param(
            "payments/payments.csv",
            _negative_payment_5,
            id="P3_negative_payment",
            marks=pytest.mark.xfail(strict=True, reason="F-M2: negative payments pass"),
        ),
    ],
)
async def test_planted_bad_money_is_caught(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    relative: str,
    edit: object,
) -> None:
    package, tiny = copy_golden(tmp_path)
    plant(tiny, relative, edit)
    redirect(monkeypatch, package)
    run = await run_golden(session_factory, tmp_path / "work")
    assert _caught(run), run.quality_failed


def _failure_class_of(exc: BaseException) -> str | None:
    value = getattr(exc, "failure_class", None)
    return None if value is None else str(getattr(value, "value", value))


@pytest.mark.xfail(
    strict=True, reason="F-M3: a non-numeric money value crashes with a raw DuckDB error"
)
async def test_planted_type_drift_is_a_classified_failure(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package, tiny = copy_golden(tmp_path)
    plant(
        tiny,
        "billing/invoices.csv",
        lambda rows: [
            {**row, "TOTAL_AMOUNT": "abc"} if row["INVOICE_ID"] == "104" else row for row in rows
        ],
    )
    redirect(monkeypatch, package)
    with pytest.raises(Exception) as caught:
        await run_golden(session_factory, tmp_path / "work")
    assert _failure_class_of(caught.value) == "SOURCE_DATA_INVALID", repr(caught.value)
    assert "abc" not in str(caught.value), "cell values must not be echoed"


@pytest.mark.xfail(strict=True, reason="F-M4: a legitimately empty source fails execution")
async def test_planted_header_only_source_executes(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package, tiny = copy_golden(tmp_path)
    plant(tiny, "payments/refunds.csv", lambda rows: [])
    redirect(monkeypatch, package)
    run = await run_golden(session_factory, tmp_path / "work")
    planted = EXPECTED["planted"]["P5_header_only_refunds"]
    assert run.result.execute_ok, run.result.fail_reason
    assert _totals(run) == planted["totals_after_fix"]
    assert len(run.mart()) == planted["mart_rows_after_fix"]


@pytest.mark.xfail(strict=True, reason="F-M5: per-file fixture hashes are never verified")
async def test_tampered_source_file_is_rejected(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package, tiny = copy_golden(tmp_path)
    lines = tiny / "v1" / "csv" / "billing" / "invoice_lines.csv"
    # Change one amount after the manifest was pinned: 200.00 -> 900.00.
    lines.write_bytes(lines.read_bytes().replace(b",2,100.00,200.00,", b",2,100.00,900.00,", 1))
    pinned = (tiny / "manifest.json").read_text(encoding="utf-8")
    assert hashlib.sha256(lines.read_bytes()).hexdigest() not in pinned
    redirect(monkeypatch, package)
    with pytest.raises(Exception) as caught:
        await run_golden(session_factory, tmp_path / "work")
    assert _failure_class_of(caught.value) == "SOURCE_DATA_INVALID", repr(caught.value)


@pytest.mark.xfail(strict=True, reason="F-H2: the business request text is ignored")
async def test_off_scope_request_on_golden_data_is_blocked(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redirect(monkeypatch)
    run = await run_golden(
        session_factory,
        tmp_path / "work",
        requirement="Build a churn prediction feature table from support tickets in BigQuery.",
    )
    assert run.result.blocked
    assert run.result.verifier is None
    assert run.result.generated is None
