"""Env-gated synthetic Interview demo runner. Reuses the offline benchmark path."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aide.app.benchmarking.errors import DemoBusyError
from aide.app.benchmarking.runner import run_offline_benchmark
from aide.app.benchmarking.summary import summarize_interview_demo
from aide.app.supervisor import InterviewResult
from aide.domain.benchmark import (
    INTERVIEW_REQUEST,
    BenchmarkResult,
    InterviewDemoSummary,
    LiveSmokeStatus,
)


class SyntheticInterviewDemoService:
    """Run only the accepted synthetic Interview scenario. No client SQL or credentials."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        work_root_factory: Callable[[], Path] | None = None,
    ) -> None:
        self._factory = session_factory
        self._active = False
        self._work_root_factory = work_root_factory

    def try_begin(self) -> bool:
        """Reserve the single scenario runner. Synchronous so two requests cannot both pass."""
        if self._active:
            return False
        self._active = True
        return True

    def end(self) -> None:
        self._active = False

    async def execute_benchmark(
        self,
    ) -> tuple[BenchmarkResult, InterviewResult, InterviewResult]:
        if self._work_root_factory is not None:
            return await self._run_benchmark(self._work_root_factory())
        # Results are persisted to the control plane; the DuckDB/dbt work tree is scratch.
        with tempfile.TemporaryDirectory(prefix="aide-interview-demo-") as work_dir:
            return await self._run_benchmark(Path(work_dir))

    async def _run_benchmark(
        self, work_root: Path
    ) -> tuple[BenchmarkResult, InterviewResult, InterviewResult]:
        return await run_offline_benchmark(
            self._factory,
            work_root,
            requirement=INTERVIEW_REQUEST,
            live_smoke=LiveSmokeStatus.NOT_RUN,
            live_smoke_detail="synthetic deployment does not require Snowflake credentials",
        )

    async def run_synthetic_demo(self) -> InterviewDemoSummary:
        if not self.try_begin():
            raise DemoBusyError("synthetic interview demo is already running")
        try:
            report, first, _second = await self.execute_benchmark()
            return summarize_interview_demo(report, first)
        finally:
            self.end()


__all__ = ["SyntheticInterviewDemoService"]
