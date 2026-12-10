"""The token-gated HTTP demo endpoint, served end to end on the golden dataset."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import count
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.e2e.golden_support import redirect
from tests.integration.conftest import database_engine as database_engine
from tests.integration.conftest import migrated_database as migrated_database
from tests.integration.conftest import session_factory as session_factory

from aide.api.app import DEMO_TOKEN_HEADER, create_app
from aide.app.benchmarking.service import SyntheticInterviewDemoService
from aide.app.runtime import build_offline_stack
from aide.app.supervisor import InterviewResult
from aide.domain.benchmark import BenchmarkResult

pytestmark = [pytest.mark.e2e_golden, pytest.mark.asyncio]

DEMO_TOKEN = "gold-e2e"


def _work_roots(tmp_path: Path) -> Iterator[Path]:
    for index in count():
        root = tmp_path / f"run-{index}"
        root.mkdir()
        yield root


async def test_http_demo_serves_a_verified_run_on_golden_data(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redirect(monkeypatch)
    roots = _work_roots(tmp_path)
    demo = SyntheticInterviewDemoService(session_factory, work_root_factory=lambda: next(roots))
    runs: list[InterviewResult] = []
    original = demo.execute_benchmark

    async def recording() -> tuple[BenchmarkResult, InterviewResult, InterviewResult]:
        report, first, second = await original()
        runs.extend((first, second))
        return report, first, second

    monkeypatch.setattr(demo, "execute_benchmark", recording)
    app = create_app(
        build_offline_stack(session_factory), interview_demo=demo, demo_token=DEMO_TOKEN
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://golden") as client:
        assert (await client.get("/healthz")).json() == {"status": "ok"}
        assert (await client.post("/v1/interview/demo")).status_code == 401
        bad = await client.post("/v1/interview/demo", headers={DEMO_TOKEN_HEADER: "wrong"})
        assert bad.status_code == 401
        body_rejected = await client.post(
            "/v1/interview/demo",
            headers={DEMO_TOKEN_HEADER: DEMO_TOKEN},
            json={"sql": "DROP TABLE x"},
        )
        assert body_rejected.status_code == 400
        response = await client.post("/v1/interview/demo", headers={DEMO_TOKEN_HEADER: DEMO_TOKEN})

    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["workflow_status"] == "VERIFIED"
    assert summary["verifier_verdict"] == "PASS"
    assert summary["benchmark_verdict"] == "PASS"
    assert summary["determinism"] is True
    assert summary["evidence_complete"] is True
    assert summary["evidence_completeness_pct"] == 100
    assert len(summary["workflow_ids"]) == 2
    drift = summary["schema_drift"]
    assert drift["detected"] is True
    assert drift["failure_class"] == "SCHEMA_MISMATCH"
    assert drift["asset"] == "VANTARA_RAW.BILLING.INVOICES"
    metrics = summary["benchmark_metrics"]
    assert metrics["automatic_repairs"] == 1
    assert metrics["human_interventions"] == 0
    assert DEMO_TOKEN not in response.text
    # Both benchmark runs read the golden data: 11 hand-computed mart rows each.
    assert [run.quality.row_count if run.quality else None for run in runs] == [11, 11]
