"""Text2SQL: generate a read-only SELECT, then classify, scope-check and EXPLAIN it."""

from __future__ import annotations

import pytest

from aide.app.text2sql import (
    LLM_MODE,
    MAX_QUESTION_CHARS,
    Text2SqlService,
)


@pytest.fixture
def service() -> Text2SqlService:
    return Text2SqlService()


@pytest.mark.asyncio
async def test_question_generates_validated_read_only_select(service: Text2SqlService) -> None:
    result = await service.ask("Total order amount per customer")

    assert result.question == "Total order amount per customer"
    assert result.sql.upper().startswith("SELECT")
    assert result.dialect == "snowflake"
    assert result.classification.is_read_only is True
    assert result.classification.statement_types == ("SELECT",)
    assert "RAW.SALES.ORDERS" in result.classification.objects_read
    assert result.scope.in_scope is True
    assert result.explain.ran is True
    assert result.explain.valid is True
    assert result.accepted is True
    assert result.refusal_reason is None


@pytest.mark.asyncio
async def test_labels_are_honest_without_a_live_llm(service: Text2SqlService) -> None:
    first = await service.ask("Total order amount per customer")
    second = await service.ask("How many orders shipped to EMEA last week?")

    assert LLM_MODE == "recorded_replay"
    assert first.llm_mode == "recorded_replay"
    assert "No live LLM" in first.llm_label
    assert "same" in first.llm_label
    assert "synthetic" in first.explain.target_label
    # The recorded replay does not read the question; the label above says so.
    assert first.sql == second.sql


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM RAW.SALES.ORDERS",
        "UPDATE RAW.SALES.ORDERS SET AMOUNT = 0",
        "INSERT INTO RAW.SALES.ORDERS VALUES (9, 9, '2026-01-01', 1)",
        "DROP TABLE RAW.SALES.ORDERS",
        "TRUNCATE TABLE RAW.SALES.ORDERS",
        "MERGE INTO RAW.SALES.ORDERS t USING RAW.SALES.CUSTOMERS s "
        "ON t.CUSTOMER_ID = s.CUSTOMER_ID WHEN MATCHED THEN DELETE",
        "CREATE TABLE AIDE_DEV.PUBLIC.COPY AS SELECT * FROM RAW.SALES.ORDERS",
        "ALTER TABLE RAW.SALES.ORDERS ADD COLUMN X NUMBER",
        "GRANT SELECT ON TABLE RAW.SALES.ORDERS TO ROLE PUBLIC",
        "SELECT 1; DROP TABLE RAW.SALES.ORDERS",
        "SHOW TABLES",
        "EXECUTE IMMEDIATE 'DROP TABLE RAW.SALES.ORDERS'",
    ],
)
@pytest.mark.asyncio
async def test_write_and_non_select_sql_is_refused_before_explain(
    service: Text2SqlService, sql: str
) -> None:
    result = await service.validate(sql)

    assert result.accepted is False
    assert result.refusal_reason is not None
    assert result.explain.ran is False
    assert result.explain.valid is None


@pytest.mark.asyncio
async def test_create_is_refused_even_though_the_fake_warehouse_would_explain_it(
    service: Text2SqlService,
) -> None:
    result = await service.validate("CREATE TABLE AIDE_DEV.PUBLIC.X AS SELECT 1 AS A")

    assert result.accepted is False
    assert result.classification.is_read_only is False
    assert result.explain.ran is False


@pytest.mark.asyncio
async def test_out_of_scope_table_is_refused(service: Text2SqlService) -> None:
    result = await service.validate("SELECT * FROM OTHER.SECRET.CUSTOMERS")

    assert result.classification.is_read_only is True
    assert result.scope.in_scope is False
    assert result.scope.out_of_scope_objects == ("OTHER.SECRET.CUSTOMERS",)
    assert result.accepted is False
    assert result.explain.ran is False


@pytest.mark.asyncio
async def test_unqualified_table_is_refused(service: Text2SqlService) -> None:
    result = await service.validate("SELECT * FROM ORDERS")

    assert result.scope.in_scope is False
    assert result.accepted is False
    assert result.refusal_reason is not None
    assert "fully qualified" in result.refusal_reason


@pytest.mark.asyncio
async def test_unparseable_sql_is_refused(service: Text2SqlService) -> None:
    result = await service.validate("SELEC amount FROM")

    assert result.accepted is False
    assert result.classification.parse_ok is False
    assert result.explain.ran is False


@pytest.mark.asyncio
async def test_explain_failure_is_reported(service: Text2SqlService) -> None:
    result = await service.validate("SELECT NO_SUCH_COLUMN FROM RAW.SALES.ORDERS")

    assert result.scope.in_scope is True
    assert result.explain.ran is True
    assert result.explain.valid is False
    assert result.explain.error_message
    assert result.accepted is False


@pytest.mark.parametrize("question", ["", "   ", "x" * (MAX_QUESTION_CHARS + 1)])
@pytest.mark.asyncio
async def test_question_bounds(service: Text2SqlService, question: str) -> None:
    with pytest.raises(ValueError):
        await service.ask(question)
