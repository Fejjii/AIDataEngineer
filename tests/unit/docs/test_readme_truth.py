"""Audit F-L3, F-M9: README numbers come from the benchmark JSON; descriptions stay honest."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from aide.app.benchmarking.readme_metrics import (
    BENCHMARK_METRICS_PATH,
    README_METRIC_FIELDS,
    read_metrics_block,
    render_metrics_table,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
README = REPO_ROOT / "README.md"


def _committed_metrics() -> dict[str, object]:
    loaded: dict[str, object] = json.loads(
        (REPO_ROOT / BENCHMARK_METRICS_PATH).read_text(encoding="utf-8")
    )
    return loaded


def test_committed_benchmark_metrics_cover_every_readme_row() -> None:
    metrics = _committed_metrics()
    for field, _label in README_METRIC_FIELDS:
        assert field in metrics, field


def test_readme_benchmark_table_is_generated_from_the_benchmark_json() -> None:
    block = read_metrics_block(README.read_text(encoding="utf-8"))
    assert block == render_metrics_table(_committed_metrics())


def test_readme_counts_match_the_benchmark_json() -> None:
    metrics = _committed_metrics()
    readme = README.read_text(encoding="utf-8")
    assert f"| Tests executed | {metrics['tests_executed']} |" in readme
    assert f"| Quality checks | {metrics['quality_checks_executed']} |" in readme


def test_readme_does_not_claim_there_is_no_product_ui() -> None:
    assert "no product UI" not in README.read_text(encoding="utf-8")


def test_readme_labels_the_scorecard_estimate() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "stays only in" not in readme
    assert "labelled `ESTIMATED`" in readme


def test_package_description_says_recorded_model_outputs() -> None:
    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    description = project["project"]["description"]
    assert "autonomous" not in description.lower()
    assert "recorded model outputs" in description


def test_readme_says_model_outputs_are_recorded() -> None:
    readme = README.read_text(encoding="utf-8")
    assert "recorded model outputs" in readme
    assert "no live LLM" in readme
