"""F-M1/F-M2 regression: null and negative money amounts must fail the quality gates."""

from __future__ import annotations

import csv
import shutil
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import duckdb
import pytest
import yaml
from tests.unit.quality.test_business_correctness import _build

from aide.capabilities.io import GenerateTransformationInput
from aide.connectors.dbt.fake import FakeDbtConnector
from aide.generation.vantara import generate_vantara_transformation
from aide.modelling.constants import REQUIRED_DEMO_MODELS
from aide.modelling.demo_design import vantara_model_design
from aide.quality.business_oracle import expect_business_correctness
from aide.quality.interview import evaluate_interview_quality

WORKFLOW = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
TINY = Path("synthetic/vantara/fixtures/tiny")
MONEY_COLUMNS = (
    ("stg_billing__invoice_lines", "amount"),
    ("stg_billing__invoices", "total_amount"),
    ("stg_payments__payments", "amount"),
    ("stg_payments__refunds", "amount"),
    ("fct_invoice_line", "amount"),
    ("fct_payment", "amount"),
)


def mutate_column(
    tiny_root: Path,
    destination: Path,
    *,
    relative_csv: str,
    column: str,
    every: int,
    change: Callable[[str], str],
) -> Path:
    """Copy the tiny fixture tree and rewrite ``column`` on every ``every``-th data row."""
    if not destination.exists():
        shutil.copytree(tiny_root, destination)
    for version in ("v1", "v2"):
        path = destination / version / "csv" / relative_csv
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = list(reader.fieldnames or ())
            rows = list(reader)
        for index, row in enumerate(rows):
            if index % every == 0:
                row[column] = change(row[column])
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return destination


def null_line_amounts(tiny_root: Path, destination: Path) -> Path:
    return mutate_column(
        tiny_root,
        destination,
        relative_csv="billing/invoice_lines.csv",
        column="AMOUNT",
        every=10,
        change=lambda _: "",
    )


def negative_payment_amounts(tiny_root: Path, destination: Path) -> Path:
    return mutate_column(
        tiny_root,
        destination,
        relative_csv="payments/payments.csv",
        column="AMOUNT",
        every=7,
        change=lambda value: str(-1000 * float(value)),
    )


def _schema_tests(version: str) -> list[tuple[str, str, str]]:
    generated = generate_vantara_transformation(
        GenerateTransformationInput(
            workflow_id=WORKFLOW,
            model_design=vantara_model_design(),
            fixture_version=version,  # type: ignore[arg-type]
        )
    )
    schema = next(item for item in generated.files if item.path == "models/schema.yml")
    found: list[tuple[str, str, str]] = []
    for model in yaml.safe_load(schema.content)["models"]:
        for column in model.get("columns") or []:
            for test in column.get("tests") or []:
                kind = test if isinstance(test, str) else next(iter(test))
                found.append((str(model["name"]), str(column["name"]), str(kind)))
    return found


def _failing_schema_tests(conn: duckdb.DuckDBPyConnection, version: str) -> set[str]:
    fake = cast(Any, SimpleNamespace(_conn=conn))
    failing: set[str] = set()
    for model, column, kind in _schema_tests(version):
        if model not in REQUIRED_DEMO_MODELS:
            continue
        status, _ = FakeDbtConnector._generic_test(fake, model, column, kind)
        if status != "pass":
            failing.add(f"{kind}:{model}.{column}")
    return failing


def _quality(conn: duckdb.DuckDBPyConnection) -> dict[str, bool]:
    report = evaluate_interview_quality(
        lambda sql: conn.execute(sql), required_models=REQUIRED_DEMO_MODELS
    )
    return {item.check_id: item.passed for item in report.checks} | {"__all__": report.passed}


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_generated_schema_has_not_null_on_money_columns(version: str) -> None:
    tests = set(_schema_tests(version))
    missing = [f"{m}.{c}" for m, c in MONEY_COLUMNS if (m, c, "not_null") not in tests]
    assert not missing, f"money columns without not_null: {missing}"


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_control_fixture_passes_money_contracts(version: str) -> None:
    conn = _build(version, "UTC")
    assert _failing_schema_tests(conn, version) == set()
    quality = _quality(conn)
    assert quality["__all__"], quality
    assert quality["money_amounts_not_null"]
    assert quality["money_amounts_non_negative"]
    assert quality["refunds_within_payment"]


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_null_line_amounts_fail_money_contracts(version: str, tmp_path: Path) -> None:
    root = null_line_amounts(TINY, tmp_path / "tiny")
    conn = _build(version, "UTC", fixture_root=root)
    assert "not_null:stg_billing__invoice_lines.amount" in _failing_schema_tests(conn, version)
    quality = _quality(conn)
    assert quality["__all__"] is False
    assert quality["money_amounts_not_null"] is False


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_negative_payment_amounts_fail_money_contracts(version: str, tmp_path: Path) -> None:
    root = negative_payment_amounts(TINY, tmp_path / "tiny")
    conn = _build(version, "UTC", fixture_root=root)
    quality = _quality(conn)
    assert quality["__all__"] is False
    assert quality["money_amounts_non_negative"] is False


def test_business_oracle_is_null_safe(tmp_path: Path) -> None:
    root = null_line_amounts(TINY, tmp_path / "tiny")
    expectation = expect_business_correctness("v2", csv_root=root / "v2" / "csv")
    assert expectation.null_amount_rows > 0
    control = expect_business_correctness("v2")
    assert control.null_amount_rows == 0
    invoiced = sum(item.invoiced_amount for item in expectation.currency_totals)
    assert invoiced < sum(item.invoiced_amount for item in control.currency_totals)


def add_refunds(tiny_root: Path, destination: Path, *, fractions: tuple[float, ...]) -> Path:
    """Copy the tiny fixture tree and refund the first payment ``fractions`` of its amount.

    Each fraction becomes one extra refund row on that payment, so ``(0.6, 0.6)`` is two
    partial refunds, each within the payment, that together exceed it.
    """
    shutil.copytree(tiny_root, destination)
    for version in ("v1", "v2"):
        csv_root = destination / version / "csv" / "payments"
        with (csv_root / "payments.csv").open(encoding="utf-8", newline="") as handle:
            payment = next(csv.DictReader(handle))
        refunds_path = csv_root / "refunds.csv"
        with refunds_path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = list(reader.fieldnames or ())
            rows = list(reader)
        next_id = max(int(row["REFUND_ID"]) for row in rows) + 1
        for offset, fraction in enumerate(fractions):
            extra = dict(rows[0])
            extra["REFUND_ID"] = str(next_id + offset)
            extra["PAYMENT_ID"] = payment["PAYMENT_ID"]
            extra["AMOUNT"] = f"{float(payment['AMOUNT']) * fraction:.2f}"
            rows.append(extra)
        with refunds_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return destination


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_single_refund_above_its_payment_fails(version: str, tmp_path: Path) -> None:
    # Griller round 1 on #52: the refund-within-payment check had no failing-case test.
    root = add_refunds(TINY, tmp_path / "tiny", fractions=(1.5,))
    quality = _quality(_build(version, "UTC", fixture_root=root))
    assert quality["refunds_within_payment"] is False
    assert quality["__all__"] is False


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_partial_refunds_summing_above_their_payment_fail(version: str, tmp_path: Path) -> None:
    root = add_refunds(TINY, tmp_path / "tiny", fractions=(0.6, 0.6))
    quality = _quality(_build(version, "UTC", fixture_root=root))
    assert quality["refunds_within_payment"] is False
    assert quality["__all__"] is False


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_partial_refunds_within_their_payment_pass(version: str, tmp_path: Path) -> None:
    root = add_refunds(TINY, tmp_path / "tiny", fractions=(0.1, 0.1))
    quality = _quality(_build(version, "UTC", fixture_root=root))
    assert quality["refunds_within_payment"] is True
