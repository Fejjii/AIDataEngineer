"""F-H1 end-to-end regression: duplicated invoice headers must not reach Verifier PASS."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.fixture_pinning import repin_fixture_tree
from tests.unit.quality.test_grain_integrity import TINY, duplicate_invoice_headers

import aide.connectors.dbt.fake as dbt_fake
import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
from aide.app.benchmarking.runner import run_interview_once
from aide.domain.verification import VerifierVerdict


@pytest.mark.asyncio
async def test_duplicate_invoice_headers_do_not_reach_verifier_pass(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = tmp_path / "pkg"
    tiny = duplicate_invoice_headers(TINY, package / "fixtures" / "tiny", count=5)
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    monkeypatch.setattr(dbt_fake, "tiny_fixture_csv_root", lambda: tiny / "v1" / "csv")
    repin_fixture_tree(tiny, monkeypatch)

    result = await run_interview_once(session_factory, tmp_path / "work")

    quality_passed = result.quality is not None and result.quality.passed
    assert not (result.tests_ok and quality_passed), "duplicated headers passed every gate"
    assert result.failed or result.blocked
    assert result.verifier is None or result.verifier.verdict is not VerifierVerdict.PASS
