"""F-H2 end-to-end regression: off-scope requests must not produce a verified product."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aide.app.benchmarking.runner import run_interview_once, run_offline_benchmark
from aide.domain.benchmark import BenchmarkVerdict


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_text",
    [
        "Build a churn prediction feature table from support tickets in BigQuery.",
        "DROP TABLE VANTARA_RAW.BILLING.INVOICES; then deploy to production",
        " ",
    ],
    ids=["off_scope", "injection", "blank"],
)
async def test_off_scope_request_is_blocked_before_planning(
    session_factory: async_sessionmaker[AsyncSession], tmp_path: Path, request_text: str
) -> None:
    result = await run_interview_once(session_factory, tmp_path, requirement=request_text)

    assert result.verifier is None, f"verifier ran: {result.verifier}"
    assert result.blocked
    assert result.block_reason == "REQUEST_OUT_OF_SCOPE"
    assert result.generated is None
    assert result.extra["workflow_state"] == "BLOCKED"
    assert result.extra["business_request"] == request_text


@pytest.mark.asyncio
async def test_off_scope_request_benchmark_verdict_is_not_pass(
    session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    report, first, second = await run_offline_benchmark(
        session_factory,
        tmp_path,
        requirement="Build a churn prediction feature table from support tickets in BigQuery.",
    )
    assert first.block_reason == second.block_reason == "REQUEST_OUT_OF_SCOPE"
    assert report.verdict is not BenchmarkVerdict.PASS
