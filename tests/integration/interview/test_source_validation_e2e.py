"""F-M3/F-M4 end-to-end regression for invalid and empty fixture sources."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from synthetic.vantara.validation import SourceDataInvalidError
from tests.fixture_pinning import repin_fixture_tree
from tests.unit.connectors.test_source_validation import copy_tiny, header_only, zero_byte

import aide.connectors.dbt.fake as dbt_fake
import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
from aide.app.benchmarking.runner import run_interview_once
from aide.domain.failures import FailureClass


def _redirect(monkeypatch: pytest.MonkeyPatch, package: Path, tiny: Path) -> None:
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    monkeypatch.setattr(dbt_fake, "tiny_fixture_csv_root", lambda: tiny / "v1" / "csv")
    repin_fixture_tree(tiny, monkeypatch)


@pytest.mark.asyncio
async def test_zero_byte_source_raises_classified_error(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package, tiny = copy_tiny(tmp_path)
    zero_byte(tiny, "payments/refunds.csv")
    _redirect(monkeypatch, package, tiny)
    with pytest.raises(SourceDataInvalidError) as caught:
        await run_interview_once(session_factory, tmp_path / "work")
    assert caught.value.failure_class is FailureClass.SOURCE_DATA_INVALID


@pytest.mark.asyncio
async def test_header_only_payments_source_executes(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package, tiny = copy_tiny(tmp_path)
    header_only(tiny, "payments/payments.csv")
    _redirect(monkeypatch, package, tiny)
    result = await run_interview_once(session_factory, tmp_path / "work")
    assert result.fail_reason != "EXECUTE_FAILED", result.fail_reason
    assert result.execute_ok
