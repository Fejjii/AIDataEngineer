"""F-M1/F-M2 end-to-end regression: bad money amounts must not reach Verifier PASS."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.fixture_pinning import repin_fixture_tree
from tests.unit.quality.test_money_contracts import (
    TINY,
    negative_payment_amounts,
    null_line_amounts,
)

import aide.connectors.dbt.fake as dbt_fake
import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
from aide.app.benchmarking.runner import run_interview_once
from aide.domain.verification import VerifierVerdict


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutate", [null_line_amounts, negative_payment_amounts], ids=["null_lines", "negative_pay"]
)
async def test_bad_money_amounts_do_not_reach_verifier_pass(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutate: Callable[[Path, Path], Path],
) -> None:
    package = tmp_path / "pkg"
    tiny = mutate(TINY, package / "fixtures" / "tiny")
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    monkeypatch.setattr(dbt_fake, "tiny_fixture_csv_root", lambda: tiny / "v1" / "csv")
    repin_fixture_tree(tiny, monkeypatch)

    result = await run_interview_once(session_factory, tmp_path / "work")

    quality_passed = result.quality is not None and result.quality.passed
    assert not (result.tests_ok and quality_passed), "bad money amounts passed every gate"
    assert result.failed or result.blocked
    assert result.verifier is None or result.verifier.verdict is not VerifierVerdict.PASS
