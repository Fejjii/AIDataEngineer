"""Read-only MCP run tools against PostgreSQL, and proof the server's session cannot write."""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.conftest import SYNC_DATABASE_URL

from aide.app.console.runs import ReadOnlyRunReader
from aide.app.console.snapshot import SNAPSHOT_SCHEMA_VERSION
from aide.app.text2sql import Text2SqlService
from aide.cli.mcp import McpServer
from aide.cli.mcp.main import read_only_session_factory
from aide.domain.artifacts import ArtifactProvenance, ExecutionMode
from aide.domain.identity import canonical_json_bytes
from aide.persistence.console import SNAPSHOT_ARTIFACT_TYPE, ConsoleRunRepository, console_now
from aide.persistence.models import (
    ArtifactModel,
    AuditEventModel,
    OperatorConsoleRunModel,
    WorkflowModel,
)
from aide.persistence.repositories import ArtifactRepository


def _snapshot(workflow_id: UUID) -> dict[str, Any]:
    return {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "artifact_type": SNAPSHOT_ARTIFACT_TYPE,
        "scenario_id": "synthetic-scenario",
        "execution_label": "Synthetic fixtures",
        "business_correctness": "Not claimed",
        "limitations": ["synthetic only"],
        "benchmark_verdict": "PASS",
        "workflow_outcome": "SUCCEEDED",
        "determinism_equivalent": True,
        "evidence_completeness_pct": 100.0,
        "evidence_complete": True,
        "metrics": {"models_generated": 3, "governed_tool_operations": 12},
        "workflows": [
            {
                "workflow_id": str(workflow_id),
                "benchmark_outcome": "SUCCEEDED",
                "verifier_verdict": "PASS",
                "fail_reason": None,
                "block_reason": None,
                "tests_executed": 43,
                "quality_checks_executed": 35,
                "original_sql": "SELECT 1",
                "output_preview": {"rows": [{"customer": "Synthetic Co"}]},
            }
        ],
    }


async def _seed(factory: async_sessionmaker[AsyncSession]) -> tuple[UUID, UUID, UUID]:
    completed, failed, workflow_id = uuid4(), uuid4(), uuid4()
    body = _snapshot(workflow_id)
    digest = hashlib.sha256(canonical_json_bytes(body)).hexdigest()
    async with factory() as db, db.begin():
        db.add(WorkflowModel(workflow_id=workflow_id, state="COMPLETED"))
        await db.flush()
        stored = await ArtifactRepository(db).add(
            workflow_id=workflow_id,
            task_id=None,
            artifact_type=SNAPSHOT_ARTIFACT_TYPE,
            version=1,
            schema_version=SNAPSHOT_SCHEMA_VERSION,
            sha256=digest,
            provenance=ArtifactProvenance(
                execution_mode=ExecutionMode.MOCK,
                connector_id=None,
                connector_version=None,
                capability_id="operator_console",
                capability_version=1,
                operation_idempotency_key=digest,
                resolved_input_digest=digest,
            ),
            body=body,
        )
        repo = ConsoleRunRepository(db)
        for run_id in (completed, failed):
            await repo.add(run_id=run_id, principal_id=uuid4(), started_at=console_now())
        await repo.complete(
            completed,
            workflow_ids=[str(workflow_id)],
            snapshot_artifact_id=stored.artifact_id,
            finished_at=console_now(),
        )
        await repo.fail(failed, message="synthetic failure", finished_at=console_now())
    return completed, failed, workflow_id


async def _counts(factory: async_sessionmaker[AsyncSession]) -> tuple[int, ...]:
    models: tuple[type[object], ...] = (
        OperatorConsoleRunModel,
        ArtifactModel,
        WorkflowModel,
        AuditEventModel,
    )
    values: list[int] = []
    async with factory() as db:
        for model in models:
            values.append(int(await db.scalar(select(func.count()).select_from(model)) or 0))
    return tuple(values)


async def _tool(server: McpServer, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    response = await server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert response is not None
    result: dict[str, Any] = response["result"]
    return result


@pytest.mark.asyncio
async def test_list_runs_and_scorecard_read_persisted_runs(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    completed, failed, workflow_id = await _seed(session_factory)
    read_only = read_only_session_factory(SYNC_DATABASE_URL)
    server = McpServer(runs=ReadOnlyRunReader(read_only), sql=Text2SqlService())
    before = await _counts(session_factory)

    listed = await _tool(server, "list_runs", {"limit": 10})
    card = await _tool(server, "get_run_scorecard", {"run_id": str(completed)})
    failed_card = await _tool(server, "get_run_scorecard", {"run_id": str(failed)})
    missing = await _tool(server, "get_run_scorecard", {"run_id": str(uuid4())})
    malformed = await _tool(server, "get_run_scorecard", {"run_id": "not-a-uuid"})

    runs = {item["run_id"]: item for item in listed["structuredContent"]["runs"]}
    assert listed["isError"] is False
    assert runs[str(completed)]["status"] == "completed"
    assert runs[str(completed)]["benchmark_verdict"] == "PASS"
    assert runs[str(completed)]["verifier_verdict"] == "PASS"
    assert runs[str(failed)]["status"] == "failed"

    scorecard = card["structuredContent"]
    assert card["isError"] is False
    assert scorecard["scorecard_available"] is True
    assert scorecard["benchmark_verdict"] == "PASS"
    assert scorecard["evidence_complete"] is True
    assert scorecard["metrics"]["models_generated"] == 3
    assert scorecard["workflows"] == [
        {
            "workflow_id": str(workflow_id),
            "benchmark_outcome": "SUCCEEDED",
            "verifier_verdict": "PASS",
            "fail_reason": None,
            "block_reason": None,
            "tests_executed": 43,
            "quality_checks_executed": 35,
        }
    ]
    # Row previews and SQL bodies stay out of the scorecard.
    assert "output_preview" not in str(scorecard)
    assert "original_sql" not in str(scorecard)

    assert failed_card["structuredContent"]["scorecard_available"] is False
    assert failed_card["structuredContent"]["error_message"] == "synthetic failure"
    assert missing["isError"] is True
    assert malformed["isError"] is True
    assert await _counts(session_factory) == before


@pytest.mark.asyncio
async def test_mcp_database_session_refuses_writes(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    del session_factory  # truncates the control-plane tables first
    read_only = read_only_session_factory(SYNC_DATABASE_URL)
    async with read_only() as db:
        with pytest.raises(DBAPIError, match="read-only transaction"):
            await db.execute(
                text(
                    "INSERT INTO workflows (workflow_id, state, version, cancellation_epoch, "
                    "created_at, updated_at) VALUES (gen_random_uuid(), 'X', 1, 0, now(), now())"
                )
            )
