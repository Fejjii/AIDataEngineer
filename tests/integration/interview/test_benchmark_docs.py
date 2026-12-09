"""Audit F-L3: the committed benchmark JSON behind the README equals a fresh offline run."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aide.app.benchmarking.readme_metrics import (
    BENCHMARK_METRICS_PATH,
    benchmark_json_metrics,
    readme_metrics,
)
from aide.app.benchmarking.runner import run_offline_benchmark

REPO_ROOT = Path(__file__).resolve().parents[3]


async def test_committed_benchmark_metrics_match_a_fresh_offline_run(
    session_factory: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    report, _first, _second = await run_offline_benchmark(session_factory, tmp_path)
    committed = json.loads((REPO_ROOT / BENCHMARK_METRICS_PATH).read_text(encoding="utf-8"))
    measured = readme_metrics(benchmark_json_metrics(report))
    assert measured == committed, (
        "README benchmark numbers are stale: run "
        "`uv run aide interview benchmark --json > /tmp/benchmark.json && "
        "uv run python scripts/update_benchmark_readme.py /tmp/benchmark.json`"
    )
