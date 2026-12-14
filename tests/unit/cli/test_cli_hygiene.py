"""Audit F-L1, F-L2, F-L5: CLI errors, temp cleanup and tracked-file hygiene."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from synthetic.vantara.build import build_fixtures
from synthetic.vantara.config import PACKAGE_ROOT, Profile
from typer.testing import CliRunner

from aide.app.benchmarking import service as service_module
from aide.app.benchmarking.service import SyntheticInterviewDemoService
from aide.cli.main import app

UNREACHABLE_URL = "postgresql+psycopg://postgres:not-a-real-pw@127.0.0.1:1/aide"


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["interview", "demo"], id="interview-demo"),
        pytest.param(["interview", "benchmark"], id="interview-benchmark"),
        pytest.param(["slice", "run-offline"], id="slice-run-offline"),
    ],
)
def test_unreachable_database_is_a_one_line_error(
    args: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIDE_DATABASE_URL", UNREACHABLE_URL)
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 2, result.output
    assert isinstance(result.exception, SystemExit)
    assert "Traceback" not in result.output
    assert "not-a-real-pw" not in result.output
    assert "database" in result.output.lower()
    assert len(result.output.strip().splitlines()) == 1


def test_build_fixtures_writes_expected_files_under_output_root(tmp_path: Path) -> None:
    committed = PACKAGE_ROOT / "expected" / "tiny" / "summary.json"
    before = committed.read_bytes()
    result = build_fixtures(Profile.TINY, output_root=tmp_path / "tiny")
    assert result.expected_dir.is_relative_to(tmp_path)
    assert (result.expected_dir / "summary.json").is_file()
    assert committed.read_bytes() == before


def test_build_fixtures_cli_honours_output_root(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app,
        ["demo", "build-fixtures", "--profile", "tiny", "--output-root", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert Path(payload["expected_dir"]).is_relative_to(tmp_path)


async def test_demo_service_removes_its_work_root(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Path] = []

    async def fake_benchmark(_factory: Any, work_root: Path, **_kwargs: Any) -> Any:
        assert work_root.is_dir()
        (work_root / "artifact.txt").write_text("synthetic", encoding="utf-8")
        seen.append(work_root)
        return ("report", "first", "second")

    monkeypatch.setattr(service_module, "run_offline_benchmark", fake_benchmark)
    service = SyntheticInterviewDemoService(session_factory=None)  # type: ignore[arg-type]
    await service.execute_benchmark()
    assert len(seen) == 1
    assert not seen[0].exists()
