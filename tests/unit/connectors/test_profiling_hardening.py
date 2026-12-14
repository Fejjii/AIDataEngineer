"""Audit F-L6, F-L7: exact candidate keys, duplicate groups, budgets, value-based PII masking."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from tests.connectors.contract.conftest import make_context

from aide.capabilities.io import (
    Budget,
    ColumnSpec,
    DescribeAssetOutput,
    ProfileColumn,
    ProfileDatasetInput,
    TopValue,
)
from aide.connectors.base.v1_instances import SNOWFLAKE_RO
from aide.connectors.snowflake import fake as fake_module
from aide.connectors.snowflake import masking as connector_masking
from aide.connectors.snowflake.errors import SnowflakeMappedError
from aide.connectors.snowflake.fake import FakeSnowflakeConnector
from aide.connectors.snowflake.real import RealSnowflakeConnector
from aide.connectors.snowflake.specs import FAKE_SNOWFLAKE_RO
from aide.domain.failures import FailureClass
from aide.domain.pii import iban_checksum_ok, redact_pii_text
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


def _orders(duplicated: int, rows: int = ROWS) -> FakeSnowflakeConnector:
    """``rows`` synthetic orders; the last ``duplicated`` rows repeat an earlier ORDER_ID."""
    connector = FakeSnowflakeConnector(FAKE_SNOWFLAKE_RO)
    connector._duck('DELETE FROM "RAW.SALES.ORDERS"')
    connector._duck(
        f"""
        INSERT INTO "RAW.SALES.ORDERS"
        SELECT
            CASE WHEN i > {rows - duplicated} THEN i - {rows - duplicated} ELSE i END,
            10 + (i % 3),
            TIMESTAMP '2026-01-01' + INTERVAL (i) MINUTE,
            i * 1.5
        FROM range(1, {rows + 1}) AS t(i)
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


async def test_sampled_profile_never_reports_a_false_exact_key() -> None:
    # The audit F-L6 case: 300k rows, 3,000 duplicated ORDER_IDs, max_rows=1000. A 1,000-row
    # sample almost never holds both rows of a duplicate pair, so it looks exactly unique.
    budget = Budget(max_rows=1000, max_bytes=1_000_000, max_seconds=60)
    profile = await _profile(_orders(duplicated=3000, rows=300_000), budget)
    assert profile.sampled
    assert ("ORDER_ID",) not in {item.columns for item in profile.candidate_keys}


async def test_sampled_profile_of_a_unique_column_does_not_claim_an_exact_key() -> None:
    # A sample can show a column is not a key, never that it is one.
    budget = Budget(max_rows=1000, max_bytes=1_000_000, max_seconds=60)
    profile = await _profile(_orders(duplicated=0), budget)
    assert profile.sampled
    assert profile.candidate_keys == ()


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


# Round-2 PII gaps (Griller): national, US and 00-prefixed phones, lower-case IBANs,
# nested dict/list values, connector bytes, and min/max and connector top-value redaction.
RAW_NATIONAL_PHONE = "020 7946 0958"
RAW_US_PHONE = "(555) 010-4477"
RAW_US_DASHED_PHONE = "555-010-4477"
RAW_00_PHONE = "0044 20 7946 0958"
RAW_LOWER_IBAN = "de89370400440532013000"
RAW_LOWER_SPACED_IBAN = "gb82 west 1234 5698 7654 32"


@pytest.mark.parametrize(
    "raw",
    [
        RAW_NATIONAL_PHONE,
        RAW_US_PHONE,
        RAW_US_DASHED_PHONE,
        RAW_00_PHONE,
        RAW_LOWER_IBAN,
        RAW_LOWER_SPACED_IBAN,
    ],
)
@pytest.mark.parametrize("layer", [connector_masking, profiling_masking])
def test_more_phone_and_iban_formats_are_masked(raw: str, layer: Any) -> None:
    masked = layer.mask_row({"NOTES": f"reach me on {raw} today"}, sensitive=set())
    assert raw not in masked["NOTES"]
    assert masked["NOTES"].startswith("reach me on ")


@pytest.mark.parametrize(
    "kept",
    [
        "2026-01-01",
        "2026-01-01T00:00:00+00:00",
        "05-06-2026",
        "INV-000123",
        "ORD-2026-000042",
        "12345.67",
        "ENTERPRISE",
        "this test text",
        "pay 1500 EUR by 2026-03-26",
    ],
)
@pytest.mark.parametrize("layer", [connector_masking, profiling_masking])
def test_non_pii_text_is_unchanged(kept: str, layer: Any) -> None:
    assert layer.mask_row({"NOTES": kept}, sensitive=set())["NOTES"] == kept


@pytest.mark.parametrize("layer", [connector_masking, profiling_masking])
def test_nested_dict_and_list_values_are_masked(layer: Any) -> None:
    row = {
        "PAYLOAD": {
            "note": f"contact {RAW_EMAIL}",
            "email": "plain-value",
            "tags": ["ok", f"call {RAW_PHONE}"],
            "account": {"iban": RAW_IBAN, "amount": 10.5},
        },
        "ITEMS": [f"iban {RAW_LOWER_IBAN}", {"phone": RAW_US_PHONE}, 7],
    }
    masked = layer.mask_row(row, sensitive=set())
    text = repr(masked)
    for raw in (RAW_EMAIL, RAW_PHONE, RAW_IBAN, RAW_LOWER_IBAN, RAW_US_PHONE, "plain-value"):
        assert raw not in text, raw
    assert masked["PAYLOAD"]["account"]["amount"] == 10.5
    assert masked["PAYLOAD"]["tags"][0] == "ok"
    assert masked["ITEMS"][2] == 7


def test_connector_mask_row_masks_pii_in_bytes() -> None:
    masked = connector_masking.mask_row({"BLOB": f"contact {RAW_EMAIL}".encode()}, sensitive=set())
    assert RAW_EMAIL not in str(masked["BLOB"])
    assert RAW_EMAIL.encode() not in repr(masked["BLOB"]).encode()


def test_profile_min_max_mask_embedded_pii() -> None:
    column = ProfileColumn(
        name="NOTES",
        null_ratio=0.0,
        distinct_ratio=1.0,
        min=f"a {RAW_EMAIL}",
        max=f"z {RAW_LOWER_IBAN}",
        mean=None,
        top_values=(),
        inferred_semantic="TEXT",
    )
    (masked,) = profiling_masking.mask_profile_columns((column,), pii_columns=frozenset())
    assert RAW_EMAIL not in str(masked.min)
    assert RAW_LOWER_IBAN not in str(masked.max)
    assert str(masked.min).startswith("a ")


async def test_fake_connector_profile_redacts_pii_in_top_values_and_min_max() -> None:
    connector = _orders(duplicated=0)
    connector._duck("""CREATE TABLE "RAW.SALES.NOTES" ("NOTE" VARCHAR)""")
    connector._duck(
        """INSERT INTO "RAW.SALES.NOTES" VALUES (?), (?)""",
        [f"a {RAW_EMAIL}", f"z {RAW_NATIONAL_PHONE}"],
    )
    table = AssetRef(
        connector_id=FAKE_SNOWFLAKE_RO.connector_id,
        address=("RAW", "SALES", "NOTES"),
        kind=AssetKind.TABLE,
        platform_type="snowflake",
    )
    profile = await connector.profile_dataset(
        ProfileDatasetInput(asset=table, budget=WIDE_BUDGET, top_k=5), make_context()
    )
    text = repr(profile.columns)
    assert RAW_EMAIL not in text
    assert RAW_NATIONAL_PHONE not in text


# Griller round-2 follow-ups (specs/round2-followups.md).

# C1: German numbers usually keep the subscriber number in one long group.
RAW_DE_MOBILE = "0176 12345678"
RAW_DE_00_MOBILE = "0049 176 12345678"


@pytest.mark.parametrize(
    "raw", [RAW_DE_MOBILE, RAW_DE_00_MOBILE, "030 12345678", "0176-12345678", "0049 17612345678"]
)
@pytest.mark.parametrize("layer", [connector_masking, profiling_masking])
def test_national_numbers_with_one_long_group_are_masked(raw: str, layer: Any) -> None:
    masked = layer.mask_row({"NOTES": f"reach me on {raw} today"}, sensitive=set())
    assert masked["NOTES"] == "reach me on *** today"


@pytest.mark.parametrize(
    "kept", ["0800 1234", "05 2026", "01-02-2026", "0 12345678", "05-06-2026 10:00"]
)
def test_short_national_shapes_stay_readable(kept: str) -> None:
    assert redact_pii_text(kept) == kept


def test_phone_before_a_colon_is_masked_but_a_time_is_not_glued_on() -> None:
    assert redact_pii_text(f"call {RAW_NATIONAL_PHONE}: ok") == "call ***: ok"
    assert redact_pii_text(f"call {RAW_DE_MOBILE}.") == "call ***."


# C2: a sample can show duplicates exist, never that none do.
async def test_sampled_profile_does_not_report_zero_duplicate_groups() -> None:
    budget = Budget(max_rows=1000, max_bytes=1_000_000, max_seconds=60)
    profile = await _profile(_orders(duplicated=3000, rows=300_000), budget)
    assert profile.sampled
    assert profile.duplicate_groups_estimate is None


async def test_full_profile_still_reports_exact_duplicate_groups() -> None:
    profile = await _profile(_orders(duplicated=0))
    assert not profile.sampled
    assert profile.duplicate_groups_estimate == 0


# C3: the ISO 13616 mod-97 check decides whether an IBAN-shaped token is masked.
@pytest.mark.parametrize(
    ("candidate", "valid"),
    [
        (RAW_IBAN, True),
        (RAW_SPACED_IBAN, True),
        (RAW_LOWER_IBAN, True),
        ("GB82WEST12345698765432", True),
        ("NL91ABNA0417164300", True),
        ("FR1420041010050500013M02606", True),
        ("DE89370400440532013001", False),
        ("DE00370400440532013000", False),
        ("GB82WEST1234569876543", False),
        ("DE89 3704", False),
        ("DE89-3704-0044-0532-0130-00", False),
        ("GB82WEST12345698765432" + "0" * 13, False),
    ],
)
def test_iban_checksum(candidate: str, valid: bool) -> None:
    assert iban_checksum_ok(candidate) is valid


def test_iban_shaped_token_with_a_bad_checksum_stays_readable() -> None:
    assert redact_pii_text("ref DE89370400440532013001") == "ref DE89370400440532013001"
    assert redact_pii_text(f"ref {RAW_IBAN}") == "ref ***"


ACCOUNTS = AssetRef(
    connector_id=SNOWFLAKE_RO.connector_id,
    address=("VANTARA_RAW", "CRM", "ACCOUNTS"),
    kind=AssetKind.TABLE,
    platform_type="snowflake",
)


class _ProfileSessionDouble:
    """Isolated session double for ``profile_dataset``. Never opens a Snowflake connection."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(
        self, sql: str, params: object = None
    ) -> tuple[tuple[str, ...], list[dict[str, Any]], str | None]:
        self.statements.append(sql)
        if "LIMIT" in sql:
            if '"CONTACT_EMAIL"' in sql:
                rows = [{"VALUE": RAW_EMAIL, "VALUE_COUNT": 2}]
            else:
                rows = [
                    {"VALUE": f"call {RAW_PHONE}", "VALUE_COUNT": 2},
                    {"VALUE": f"iban {RAW_IBAN}", "VALUE_COUNT": 1},
                    {"VALUE": f"desk {RAW_US_PHONE}", "VALUE_COUNT": 1},
                    {"VALUE": "ENTERPRISE", "VALUE_COUNT": 1},
                ]
            return (("VALUE", "VALUE_COUNT"), rows, "qid-top")
        stats = {
            "ROW_COUNT": 5,
            "C0_NULL_COUNT": 0,
            "C0_DISTINCT_COUNT": 4,
            "C0_MIN_VALUE": f"a {RAW_EMAIL}",
            "C0_MAX_VALUE": "z",
            "C0_MEAN_VALUE": None,
            "C1_NULL_COUNT": 0,
            "C1_DISTINCT_COUNT": 1,
            "C1_MIN_VALUE": RAW_EMAIL,
            "C1_MAX_VALUE": RAW_EMAIL,
            "C1_MEAN_VALUE": None,
        }
        return (tuple(stats), [stats], "qid-stats")


async def test_real_connector_profile_redacts_pii_in_top_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, value in {
        "SNOWFLAKE_ACCOUNT": "placeholder-account",
        "SNOWFLAKE_WAREHOUSE_DEV": "AIDE_DEV_WH",
        "SNOWFLAKE_USER_RO": "placeholder-ro-user",
        "SNOWFLAKE_PRIVATE_KEY_RO": "placeholder-ro-key",
    }.items():
        monkeypatch.setenv(name, value)
    double = _ProfileSessionDouble()

    async def run_session(*, query_tag: str, timeout_seconds: int, fn: Any) -> Any:
        return fn(double)

    connector = RealSnowflakeConnector(SNOWFLAKE_RO, run_session=run_session)
    connector._describe_cache = {}
    connector._store_describe(
        DescribeAssetOutput(
            asset=ACCOUNTS,
            columns=(
                ColumnSpec(name="NOTES", data_type="VARCHAR", nullable=True, ordinal=1),
                ColumnSpec(name="CONTACT_EMAIL", data_type="VARCHAR", nullable=True, ordinal=2),
            ),
            primary_key=None,
            row_count=None,
            snapshot_id=UUID("6ba7b810-9dad-11d1-80b4-000000000002"),
        ),
        include_constraints=False,
        include_row_count=False,
    )
    profile = await connector.profile_dataset(
        ProfileDatasetInput(asset=ACCOUNTS, budget=WIDE_BUDGET, top_k=5), make_context()
    )
    assert any("LIMIT" in sql for sql in double.statements)
    notes, email = profile.columns
    text = repr(profile.columns)
    for raw in (RAW_EMAIL, RAW_PHONE, RAW_IBAN, RAW_US_PHONE):
        assert raw not in text, raw
    assert [item.value_masked for item in notes.top_values] == [
        "call ***",
        "iban ***",
        "desk ***",
        "ENTERPRISE",
    ]
    assert [item.count for item in notes.top_values] == [2, 1, 1, 1]
    assert email.top_values[0].value_masked != RAW_EMAIL
    assert notes.min == "a ***@example.com"
