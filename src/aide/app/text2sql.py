"""Plain-English question to one read-only SELECT, with the validation evidence.

The pipeline reuses the existing governed building blocks and adds no new SQL
authority:

1. ``ReasoningCapabilities.generate_sql_query`` produces the SQL.
2. ``classify_sql`` must report a single read-only SELECT.
3. Every table must be fully qualified and inside the ``snowflake_ro`` allow-list.
4. Only then does the read-only fake warehouse run ``EXPLAIN`` on it.

Nothing here executes the query, writes to PostgreSQL, or goes through
``GovernedToolGateway.execute``, which persists dispatch intents and audit
events. Refused SQL never reaches ``EXPLAIN``.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

import sqlglot
from pydantic import BaseModel, ConfigDict
from sqlglot import exp

from aide.capabilities.io import (
    GenerateSqlQueryInput,
    InterpretRequirementInput,
    ValidateQueryInput,
)
from aide.connectors.base.context import CallContext, RedactionPolicy
from aide.connectors.snowflake.enforcement import allow_list_contains
from aide.connectors.snowflake.fake import CATALOGUE, FakeSnowflakeConnector
from aide.connectors.snowflake.specs import FAKE_SNOWFLAKE_RO
from aide.domain.sql import AssetKind, AssetRef, SqlClassification, SqlText
from aide.policy.sql.classifier import classify_sql
from aide.reasoning.capabilities import ReasoningCapabilities

MAX_QUESTION_CHARS = 500
MAX_SQL_CHARS = 8000
DIALECT = "snowflake"
SELECT_STATEMENT_TYPES = frozenset({"SELECT", "WITH"})

# ``aide.llm.gateway.LlmGateway`` only replays recorded responses. Until a live
# provider is wired in, every surface must say so.
LLM_MODE: Literal["recorded_replay"] = "recorded_replay"
LLM_LABEL = (
    "No live LLM is configured. The SQL is a recorded replay response: it is the "
    "same for every question and does not read the question text."
)
EXPLAIN_TARGET_LABEL = (
    "EXPLAIN ran on the in-memory synthetic warehouse fake (DuckDB), "
    "not on a live Snowflake account."
)


class ClassificationView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    parse_ok: bool
    parse_error: str | None
    statement_types: tuple[str, ...]
    is_read_only: bool
    is_multi_statement: bool
    objects_read: tuple[str, ...]
    objects_written: tuple[str, ...]
    unsafe_constructs: tuple[str, ...]


class ScopeView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    connector_id: str
    allowed_databases: tuple[str, ...]
    in_scope: bool
    out_of_scope_objects: tuple[str, ...] = ()
    unqualified_objects: tuple[str, ...] = ()


class ExplainView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ran: bool
    valid: bool | None = None
    error_code: str | None = None
    error_message: str | None = None
    target_label: str = EXPLAIN_TARGET_LABEL


class Text2SqlResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    question: str | None
    llm_mode: Literal["recorded_replay", "client_supplied"]
    llm_label: str
    dialect: str
    sql: str
    explanation: str | None
    classification: ClassificationView
    scope: ScopeView
    explain: ExplainView
    accepted: bool
    refusal_reason: str | None


class Text2SqlService:
    """Generate and validate read-only SELECT statements. Never executes or writes."""

    llm_label = LLM_LABEL
    max_question_chars = MAX_QUESTION_CHARS
    max_sql_chars = MAX_SQL_CHARS

    def __init__(self, reasoner: ReasoningCapabilities | None = None) -> None:
        self._reasoner = reasoner or ReasoningCapabilities()

    async def ask(self, question: str) -> Text2SqlResult:
        text = _bounded_question(question)
        requirement = self._reasoner.interpret_requirement(InterpretRequirementInput(text=text))
        generated = self._reasoner.generate_sql_query(
            GenerateSqlQueryInput(
                requirement=requirement,
                selected_assets=_catalogue_assets(),
                dialect=DIALECT,
            )
        )
        return await self._check(
            generated.sql.text,
            question=text,
            explanation=generated.explanation,
            llm_mode=LLM_MODE,
            llm_label=LLM_LABEL,
        )

    async def validate(self, sql: str) -> Text2SqlResult:
        if len(sql) > MAX_SQL_CHARS:
            raise ValueError(f"SQL must be at most {MAX_SQL_CHARS} characters")
        return await self._check(
            sql,
            question=None,
            explanation=None,
            llm_mode="client_supplied",
            llm_label="The SQL was supplied by the caller. No model generated it.",
        )

    async def _check(
        self,
        sql: str,
        *,
        question: str | None,
        explanation: str | None,
        llm_mode: Literal["recorded_replay", "client_supplied"],
        llm_label: str,
    ) -> Text2SqlResult:
        sql_text = SqlText(dialect=DIALECT, text=sql)
        classification = classify_sql(sql_text, connector_id=FAKE_SNOWFLAKE_RO.connector_id)
        scope = _scope(sql, classification)
        refusal = _refusal(classification, scope)
        explain = ExplainView(ran=False)
        if refusal is None:
            explain = await _explain(sql_text)
            if not explain.valid:
                refusal = "EXPLAIN did not accept the statement."
        return Text2SqlResult(
            question=question,
            llm_mode=llm_mode,
            llm_label=llm_label,
            dialect=DIALECT,
            sql=sql,
            explanation=explanation,
            classification=_classification_view(classification),
            scope=scope,
            explain=explain,
            accepted=refusal is None,
            refusal_reason=refusal,
        )


def _bounded_question(question: str) -> str:
    text = question.strip()
    if not text:
        raise ValueError("question must not be empty")
    if len(text) > MAX_QUESTION_CHARS:
        raise ValueError(f"question must be at most {MAX_QUESTION_CHARS} characters")
    return text


def _catalogue_assets() -> tuple[AssetRef, ...]:
    assets = tuple(
        AssetRef(
            connector_id=FAKE_SNOWFLAKE_RO.connector_id,
            address=(database, schema, table),
            kind=AssetKind.TABLE,
            platform_type=DIALECT,
        )
        for database, schema, table, _columns in CATALOGUE
    )
    return tuple(item for item in assets if allow_list_contains(FAKE_SNOWFLAKE_RO.allow_list, item))


def _dotted(asset: AssetRef) -> str:
    return ".".join(asset.address)


def _classification_view(classification: SqlClassification) -> ClassificationView:
    return ClassificationView(
        parse_ok=classification.parse_ok,
        parse_error=classification.parse_error,
        statement_types=classification.statement_types,
        is_read_only=classification.is_read_only,
        is_multi_statement=classification.is_multi_statement,
        objects_read=tuple(_dotted(item) for item in classification.objects_read),
        objects_written=tuple(_dotted(item) for item in classification.objects_written),
        unsafe_constructs=classification.unsafe_constructs,
    )


def _cte_names(sql: str) -> frozenset[str]:
    try:
        parsed = sqlglot.parse(sql, read=DIALECT)
    except (sqlglot.errors.ParseError, sqlglot.errors.TokenError):
        return frozenset()
    names: set[str] = set()
    for statement in parsed:
        if statement is None:
            continue
        for cte in statement.find_all(exp.CTE):
            if cte.alias:
                names.add(cte.alias.upper())
    return frozenset(names)


def _scope(sql: str, classification: SqlClassification) -> ScopeView:
    allowed = tuple(sorted(FAKE_SNOWFLAKE_RO.allow_list.databases))
    ctes = _cte_names(sql)
    unqualified: list[str] = []
    outside: list[str] = []
    for asset in (*classification.objects_read, *classification.objects_written):
        if len(asset.address) == 1 and asset.address[0].upper() in ctes:
            continue
        if len(asset.address) < 3:
            unqualified.append(_dotted(asset))
        elif not allow_list_contains(FAKE_SNOWFLAKE_RO.allow_list, asset):
            outside.append(_dotted(asset))
    return ScopeView(
        connector_id=FAKE_SNOWFLAKE_RO.connector_id,
        allowed_databases=allowed,
        in_scope=not unqualified and not outside,
        out_of_scope_objects=tuple(outside),
        unqualified_objects=tuple(unqualified),
    )


def _refusal(classification: SqlClassification, scope: ScopeView) -> str | None:
    if not classification.parse_ok:
        return f"The SQL did not parse: {classification.parse_error}"
    if classification.is_multi_statement:
        return "Only one statement is allowed."
    if not classification.is_read_only:
        return "The SQL is not read-only. Only a single SELECT is allowed."
    if not set(classification.statement_types) <= SELECT_STATEMENT_TYPES:
        kinds = ", ".join(classification.statement_types)
        return f"Only SELECT statements are allowed, not {kinds}."
    if scope.unqualified_objects:
        names = ", ".join(scope.unqualified_objects)
        return f"Tables must be fully qualified as DATABASE.SCHEMA.TABLE: {names}."
    if scope.out_of_scope_objects:
        names = ", ".join(scope.out_of_scope_objects)
        allowed = ", ".join(scope.allowed_databases)
        return f"Tables outside the read-only allow-list ({allowed}): {names}."
    return None


async def _explain(sql: SqlText) -> ExplainView:
    warehouse = FakeSnowflakeConnector(FAKE_SNOWFLAKE_RO)
    try:
        output = await warehouse.validate_query(
            ValidateQueryInput(sql=sql, mode="EXPLAIN"), _call_context(sql.text)
        )
    finally:
        await warehouse.close()
    return ExplainView(
        ran=True,
        valid=output.valid,
        error_code=output.error.code if output.error is not None else None,
        error_message=output.error.message if output.error is not None else None,
    )


def _call_context(sql: str) -> CallContext:
    digest = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    return CallContext(
        workflow_id=uuid4(),
        phase_run_id=uuid4(),
        task_id=uuid4(),
        operation_idempotency_key=digest,
        resolved_input_digest=digest,
        contract_snapshot_id=uuid4(),
        attempt_id=uuid4(),
        attempt_number=1,
        claim_epoch=1,
        cancellation_epoch=0,
        deadline=datetime.now(UTC) + timedelta(seconds=30),
        external_correlation=digest,
        redaction=RedactionPolicy(),
    )
