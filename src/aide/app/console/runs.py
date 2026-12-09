"""Read-only view of operator console runs and their persisted scorecards."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aide.app.console.present import summarize_snapshot
from aide.app.console.snapshot import READABLE_SNAPSHOT_VERSIONS
from aide.persistence.console import ConsoleRunRepository
from aide.persistence.database import read_only_unit_of_work

MAX_RUNS = 50
# Scorecard fields copied from the stored snapshot. Row previews, SQL bodies and
# test listings stay out.
_SNAPSHOT_FIELDS = (
    "scenario_id",
    "execution_label",
    "business_correctness",
    "limitations",
    "benchmark_verdict",
    "workflow_outcome",
    "determinism_equivalent",
    "evidence_completeness_pct",
    "evidence_complete",
    "metrics",
)
_WORKFLOW_FIELDS = (
    "workflow_id",
    "benchmark_outcome",
    "verifier_verdict",
    "fail_reason",
    "block_reason",
    "tests_executed",
    "quality_checks_executed",
)


class ReadOnlyRunReader:
    """Every read runs inside ``SET TRANSACTION READ ONLY``."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory

    async def list_runs(self, *, limit: int = 20) -> list[dict[str, Any]]:
        bounded = max(1, min(limit, MAX_RUNS))
        async with read_only_unit_of_work(self._factory) as db:
            repo = ConsoleRunRepository(db)
            rows = await repo.list_recent(limit=bounded)
            snapshot_ids = tuple(
                row.snapshot_artifact_id for row in rows if row.snapshot_artifact_id is not None
            )
            snapshots = await repo.snapshot_bodies(snapshot_ids)
        runs: list[dict[str, Any]] = []
        for row in rows:
            body = (
                snapshots.get(row.snapshot_artifact_id)
                if row.snapshot_artifact_id is not None
                else None
            )
            verifier, benchmark, models = summarize_snapshot(body)
            runs.append(
                {
                    "run_id": str(row.run_id),
                    "status": row.status,
                    "started_at": _stamp(row.started_at),
                    "finished_at": _stamp(row.finished_at),
                    "workflow_count": len(row.workflow_ids or []),
                    "verifier_verdict": verifier,
                    "benchmark_verdict": benchmark,
                    "models_generated": models,
                }
            )
        return runs

    async def scorecard(self, run_id: UUID) -> dict[str, Any] | None:
        async with read_only_unit_of_work(self._factory) as db:
            repo = ConsoleRunRepository(db)
            row = await repo.get(run_id)
            if row is None:
                return None
            snapshot_id = row.snapshot_artifact_id
            bodies = await repo.snapshot_bodies((snapshot_id,)) if snapshot_id else {}
            card: dict[str, Any] = {
                "run_id": str(row.run_id),
                "status": row.status,
                "started_at": _stamp(row.started_at),
                "finished_at": _stamp(row.finished_at),
                "error_message": row.error_message,
            }
        body = bodies.get(snapshot_id) if snapshot_id is not None else None
        readable = (
            isinstance(body, dict) and body.get("schema_version") in READABLE_SNAPSHOT_VERSIONS
        )
        card["scorecard_available"] = readable
        if not readable or body is None:
            return card
        for field in _SNAPSHOT_FIELDS:
            card[field] = body.get(field)
        workflows = body.get("workflows")
        card["workflows"] = [
            {field: item.get(field) for field in _WORKFLOW_FIELDS}
            for item in (workflows if isinstance(workflows, list) else [])
            if isinstance(item, dict)
        ]
        return card


def _stamp(value: object) -> str | None:
    render = getattr(value, "isoformat", None)
    if not callable(render):
        return None
    text = render(timespec="seconds")
    return text + "Z" if isinstance(text, str) else None
