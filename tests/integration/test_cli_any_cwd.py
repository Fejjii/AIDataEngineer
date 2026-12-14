"""Audit F-L1, F-L2: the installed CLI runs from any directory and cleans up after itself."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SYNC_DATABASE_URL = os.getenv(
    "AIDE_TEST_DATABASE_URL",
    "postgresql+psycopg://ubuntu@127.0.0.1:5432/aide_dev",
)


def test_interview_demo_runs_outside_the_repo_and_removes_temp_dirs(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    scratch = tmp_path / "scratch"
    elsewhere.mkdir()
    scratch.mkdir()
    env = {
        **os.environ,
        "AIDE_DATABASE_URL": SYNC_DATABASE_URL,
        "TMPDIR": str(scratch),
    }
    aide = Path(sys.executable).with_name("aide")
    completed = subprocess.run(
        [str(aide), "interview", "demo", "--json"],
        cwd=elsewhere,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    payload = json.loads(completed.stdout)
    assert payload["benchmark_verdict"] == "PASS"
    assert sorted(path.name for path in scratch.iterdir() if path.name.startswith("aide-")) == []
    assert list(elsewhere.iterdir()) == []
