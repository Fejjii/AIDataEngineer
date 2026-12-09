"""Audit F-L6, F-L7: exact candidate keys, duplicate groups, budgets, value-based PII masking."""

from __future__ import annotations

from typing import Any

import pytest
from tests.connectors.contract.conftest import make_context

from aide.capabilities.io import Budget, ProfileColumn, ProfileDatasetInput, TopValue
from aide.connectors.snowflake import fake as fake_module
from aide.connectors.snowflake import masking as connector_masking
from aide.connectors.snowflake.errors import SnowflakeMappedError
from aide.connectors.snowflake.fake import FakeSnowflakeConnector
from aide.connectors.snowflake.specs import FAKE_SNOWFLAKE_RO
from aide.domain.failures import FailureClass
from aide.domain.sql import AssetKind, AssetRef
from aide.profiling import masking as profiling_masking

ORDERS = AssetRef(
    connector_id=FAKE_SNOWFLAKE_RO.connector_id,
    address=("RAW", "SALES", "ORDERS"),
    kind=AssetKind.TABLE,
    platform_type="snowflake",
)
ROWS = 3000
DUPLICATED = 30
WIDE_BUDGET = Budget(max_rows=100_000, max_bytes=1_000_000, max_seconds=60)


def _orders(duplicated: int) -> FakeSnowflakeConnector:
    """3,000 synthetic orders; the last ``duplicated`` rows repeat an earlier ORDER_ID."""
    connector = FakeSnowflakeConnector(FAKE_SNOWFLAKE_RO)
    connector._duck('DELETE FROM "RAW.SALES.ORDERS"')
    connector._duck(
        f"""
        INSERT INTO "RAW.SALES.ORDERS"
        SELECT
            CASE WHEN i > {ROWS - duplicated} THEN i - {ROWS - duplicated} ELSE i END,
            10 + (i % 3),
            TIMESTAMP '2026-01-01' + INTERVAL (i) MINUTE,
            i * 1.5
        FROM range(1, {ROWS + 1}) AS t(i)
        """
    )
    return connector


async def _profile(connector: FakeSnowflakeConnector, budget: Budget = WIDE_BUDGET) -> Any:
    return await connector.profile_dataset(
        ProfileDatasetInput(asset=ORDERS, budget=budget, top_k=5), make_context()
    )


async def test_exactly_unique_column_is_a_candidate_key() -> None:
    profile = await _profile(_orders(duplicated=0))
    keys = {item.columns: item.uniqueness_ratio for item in profile.candidate_keys}
    assert keys[("ORDER_ID",)] == 1.0
    assert profile.duplicate_groups_estimate == 0


async def test_near_unique_column_is_not_a_candidate_key() -> None:
    profile = await _profile(_orders(duplicated=DUPLICATED))
    order_id = next(item for item in profile.columns if item.name == "ORDER_ID")
    assert order_id.distinct_ratio == pytest.approx(0.99)
    assert ("ORDER_ID",) not in {item.columns for item in profile.candidate_keys}
    assert profile.duplicate_groups_estimate == DUPLICATED


async def test_row_budget_is_enforced_by_sampling() -> None:
    budget = Budget(max_rows=1000, max_bytes=1_000_000, max_seconds=60)
    profile = await _profile(_orders(duplicated=0), budget)
    assert profile.row_count == ROWS
    assert profile.sampled
    customer = next(item for item in profile.columns if item.name == "CUSTOMER_ID")
    assert sum(item.count for item in customer.top_values) == 1000
    again = await _profile(_orders(duplicated=0), budget)
    assert again.columns == profile.columns


async def test_time_budget_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = iter(range(0, 1000, 5))
    monkeypatch.setattr(fake_module, "monotonic", lambda: float(next(ticks)))
    budget = Budget(max_rows=100_000, max_bytes=1_000_000, max_seconds=1)
    with pytest.raises(SnowflakeMappedError) as raised:
        await _profile(_orders(duplicated=0), budget)
    assert raised.value.failure is FailureClass.RESOURCE_LIMIT


RAW_EMAIL = "jane.doe@example.com"
RAW_IBAN = "DE89370400440532013000"
RAW_SPACED_IBAN = "DE89 3704 0044 0532 0130 00"
RAW_PHONE = "+44 20 7946 0958"


def _pii_row() -> dict[str, Any]:
    return {
        "NOTES": f"contact {RAW_EMAIL} about the renewal",
        "MEMO": f"pay to {RAW_SPACED_IBAN} or call {RAW_PHONE}",
        "IBAN": RAW_IBAN,
        "TAX_ID": "DE123456789",
        "BILLING_ADDRESS": "1 Synthetic Street, Testville",
        "AMOUNT": 10.5,
        "INVOICE_ID": "INV-000123",
        "ISSUED_AT": "2026-01-01T00:00:00+00:00",
        "SEGMENT": "ENTERPRISE",
    }


def _assert_no_raw_pii(masked: dict[str, Any]) -> None:
    text = " ".join(str(value) for value in masked.values())
    for raw in (RAW_EMAIL, RAW_IBAN, RAW_SPACED_IBAN, RAW_PHONE, "DE123456789", "1 Synthetic"):
        assert raw not in text, raw
    assert masked["NOTES"].startswith("contact ")
    assert masked["AMOUNT"] == 10.5
    assert masked["INVOICE_ID"] == "INV-000123"
    assert masked["ISSUED_AT"] == "2026-01-01T00:00:00+00:00"
    assert masked["SEGMENT"] == "ENTERPRISE"


def test_connector_mask_row_masks_pii_values_in_any_column() -> None:
    _assert_no_raw_pii(connector_masking.mask_row(_pii_row(), sensitive=set()))


def test_profiling_mask_row_masks_pii_values_in_any_column() -> None:
    _assert_no_raw_pii(profiling_masking.mask_row(_pii_row(), sensitive=set()))


def test_profile_top_values_mask_embedded_pii() -> None:
    column = ProfileColumn(
        name="NOTES",
        null_ratio=0.0,
        distinct_ratio=1.0,
        min=None,
        max=None,
        mean=None,
        top_values=(TopValue(value_masked=f"contact {RAW_EMAIL}", count=1),),
        inferred_semantic="TEXT",
    )
    (masked,) = profiling_masking.mask_profile_columns((column,), pii_columns=frozenset())
    assert RAW_EMAIL not in (masked.top_values[0].value_masked or "")
