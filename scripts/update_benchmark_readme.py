"""Regenerate the README benchmark table from ``aide interview benchmark --json`` output.

Usage:
    uv run aide interview benchmark --json > /tmp/benchmark.json
    uv run python scripts/update_benchmark_readme.py /tmp/benchmark.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from aide.app.benchmarking.readme_metrics import (
    BENCHMARK_METRICS_PATH,
    readme_metrics,
    render_metrics_table,
    replace_metrics_block,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    payload = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    if payload.get("benchmark_verdict") != "PASS":
        print("refusing to publish a benchmark that did not PASS", file=sys.stderr)
        return 1
    metrics = readme_metrics(payload)
    metrics_path = REPO_ROOT / BENCHMARK_METRICS_PATH
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    readme_path = REPO_ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    readme_path.write_text(
        replace_metrics_block(readme, render_metrics_table(metrics)), encoding="utf-8"
    )
    print(f"updated {BENCHMARK_METRICS_PATH} and README.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
