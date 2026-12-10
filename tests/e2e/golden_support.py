"""Point the offline Interview pipeline at the golden dataset and read its outputs.

The product reads its pinned fixtures from module-level paths. The helpers here
redirect those paths to a copy of ``tests/e2e/golden/vantara`` for one test, the
same way the Phase 2 regression tests redirect them to mutated tiny fixtures.
"""

from __future__ import annotations

import csv
import hashlib
import importlib
import json
import shutil
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import aide.app.supervisor as supervisor_module
import aide.connectors.dbt.fake as dbt_fake
import aide.connectors.snowflake.manifest as manifest
import aide.profiling.fixtures as fixtures
import aide.quality.business_oracle as business_oracle
from aide.app.interview import build_interview_stack
from aide.app.supervisor import InterviewResult
from aide.connectors.dbt.fake import FakeDbtConnector
from aide.connectors.dbt.specs import FAKE_DBT_DEV
from aide.domain.benchmark import INTERVIEW_REQUEST

GOLDEN = Path(__file__).resolve().parent / "golden"
GOLDEN_PACKAGE = GOLDEN / "vantara"
EXPECTED = json.loads((GOLDEN / "expected.json").read_text(encoding="utf-8"))

MART_SQL = """
SELECT customer_sk, cast(date_day AS varchar), currency,
       cast(invoiced_amount AS decimal(18, 2)), cast(paid_amount AS decimal(18, 2)),
       cast(refunded_amount AS decimal(18, 2)), cast(net_paid_amount AS decimal(18, 2))
FROM "AIDE_DEV"."mart_customer_revenue_daily"
ORDER BY 1, 2, 3
"""


def customer_sk(customer_id: str) -> str:
    return hashlib.md5(customer_id.encode()).hexdigest()


def copy_golden(tmp_path: Path) -> tuple[Path, Path]:
    """Copy the golden package so a test can plant an issue without touching the repo."""
    package = tmp_path / "golden_pkg"
    shutil.copytree(GOLDEN_PACKAGE, package)
    return package, package / "fixtures" / "tiny"


def repin(tiny: Path) -> None:
    """Rewrite the manifest's per-CSV SHA-256 pins after a planted data change.

    A planted data issue arrives through a correctly pinned delivery; only the
    tamper scenario changes a file without repinning it.
    """
    path = tiny / "manifest.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    for version in ("v1", "v2"):
        root = tiny / version / "csv"
        payload["file_hashes"]["csv"][version] = {
            item.relative_to(root).as_posix(): hashlib.sha256(item.read_bytes()).hexdigest()
            for item in sorted(root.rglob("*.csv"))
        }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def redirect(monkeypatch: pytest.MonkeyPatch, package: Path = GOLDEN_PACKAGE) -> None:
    """Make every fixture reader in the offline stack read ``package`` instead."""
    tiny = package / "fixtures" / "tiny"
    monkeypatch.setattr(fixtures, "TINY_FIXTURE_ROOT", tiny)
    monkeypatch.setattr(manifest, "PACKAGE_ROOT", package)
    monkeypatch.setattr(manifest, "TINY_MANIFEST_PATH", tiny / "manifest.json")
    monkeypatch.setattr(dbt_fake, "tiny_fixture_csv_root", lambda: tiny / "v1" / "csv")
    monkeypatch.setattr(business_oracle, "PACKAGE_ROOT", package)
    # Once fixture pinning (PR-5, F-M5) lands, the manifest digest is a committed
    # constant. Pin it to the golden manifest so the golden tree is a pinned delivery.
    try:
        integrity = importlib.import_module("synthetic.vantara.integrity")
    except ModuleNotFoundError:
        return
    digest = hashlib.sha256((tiny / "manifest.json").read_bytes()).hexdigest()
    for module in (integrity, manifest, supervisor_module):
        if hasattr(module, "PINNED_TINY_MANIFEST_SHA256"):
            monkeypatch.setattr(module, "PINNED_TINY_MANIFEST_SHA256", digest)


def rewrite_csv(
    path: Path,
    edit: Any,
) -> None:
    """Apply ``edit(rows) -> rows`` to a CSV file, keeping its header and line format."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or ())
        rows = list(reader)
    rows = edit(rows)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def plant(tiny: Path, relative: str, edit: Any) -> None:
    """Plant the same data issue in v1 and v2 of one table, then repin the manifest."""
    for version in ("v1", "v2"):
        rewrite_csv(tiny / version / "csv" / relative, edit)
    repin(tiny)


@dataclass(frozen=True, slots=True)
class GoldenRun:
    result: InterviewResult
    dbt: FakeDbtConnector

    def mart(self) -> list[tuple[str, str, str, Decimal, Decimal, Decimal, Decimal]]:
        return [tuple(row) for row in self.dbt._conn.execute(MART_SQL).fetchall()]

    def scalar(self, sql: str) -> Any:
        row = self.dbt._conn.execute(sql).fetchone()
        return None if row is None else row[0]

    @property
    def quality_failed(self) -> tuple[str, ...]:
        quality = self.result.quality
        if quality is None:
            return ()
        return tuple(item.check_id for item in quality.checks if not item.passed)


async def run_golden(
    session_factory: async_sessionmaker[AsyncSession],
    work_root: Path,
    *,
    requirement: str = INTERVIEW_REQUEST,
) -> GoldenRun:
    """The body of ``run_interview_once``, keeping the dbt connector to read the mart."""
    dbt = FakeDbtConnector(FAKE_DBT_DEV, work_root=work_root)
    supervisor = build_interview_stack(session_factory, work_root=work_root, dbt=dbt)
    result = await supervisor.run_customer_revenue(requirement, include_schema_drift=True)
    return GoldenRun(result=result, dbt=dbt)
