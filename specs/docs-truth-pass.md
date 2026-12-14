# Spec: docs truth pass (audit PR-11, findings F-L3, F-M9)

## Problem

- **F-L3, documentation drift.**
  - The README benchmark table said `Tests executed 23` and `Quality checks 25`. The offline
    benchmark measures `tests=25 quality_checks=33`.
  - The Technology row said FastAPI has "no product UI", but an operator console exists.
  - The README said the manual-engineering estimate "stays only in
    docs/EVALUATION_STRATEGY.md", but `aide interview benchmark` prints
    `estimated_steps_automated=9 (690 min, ESTIMATED)`.
  - Nothing tied the README numbers to a benchmark run, so they drifted silently.
- **F-M9, AI wording overclaims.** There is no live LLM: `LlmGateway` replays recorded
  structured payloads. `pyproject.toml` still described the project as an "autonomous data
  engineering control plane".

## Scope of this PR

- `aide interview benchmark --json` now also prints `value_metrics`. `benchmark_verdict`
  was already in the JSON.
- `aide.app.benchmarking.readme_metrics` selects the deterministic, measured README fields
  (no durations, no estimates) and renders the table.
- `scripts/update_benchmark_readme.py <benchmark.json>` writes
  `docs/benchmark/offline_metrics.json` and the README block between the
  `benchmark-metrics:begin/end` markers. It refuses a benchmark that did not PASS.
- Doc tests:
  - `tests/unit/docs/test_readme_truth.py` (no database): the README block equals the
    rendered committed JSON; the Tests executed and Quality checks rows match the JSON; no "no
    product UI"; the estimate is described as `ESTIMATED`; pyproject and the README say
    "recorded model outputs" and "no live LLM"; and "autonomous" is not in the package
    description.
  - `tests/integration/interview/test_benchmark_docs.py` (Postgres): the committed JSON equals
    a fresh `run_offline_benchmark`. A change that moves a count fails until the README is
    regenerated.
- README wording:
  - The benchmark source paragraph describes how the table is generated and keeps the
    15 Sep 2026 run as history (23/25).
  - The Technology row describes the operator console.
  - The estimate sentence is corrected.
  - One sentence says there is no live LLM and the gateway replays recorded model outputs.
- `pyproject.toml` description: "governed data engineering control plane with recorded model
  outputs".

## Acceptance criteria

1. On `main`'s README and pyproject, 6 of the 7 unit doc tests fail (real output in the PR).
2. After the change, every doc test passes. The README table shows 25 tests and 33 quality
   checks, generated from `docs/benchmark/offline_metrics.json`.
3. The committed JSON equals a fresh offline benchmark run.

## Not in this slice

- The GitHub repository description ("AI Data Engineer agentic platform") is a repository
  setting, not a file. Sofien should change it by hand.
- The `INTERVIEW_REQUEST` text differs from the goal printed in reports (third F-L3 bullet).
  That belongs with the request handling in PR-2.
- `docs/INTERVIEW_DEMO.md` still says 23/25. Open PR #55 already fixes it.

## Merge order

- **PR #55 (`docs/polish-readme`, Sofien's README rewrite) overlaps this PR in `README.md`.**
  Merge #55 first. Then rebase this PR: put the `benchmark-metrics` markers around #55's
  results table and run `scripts/update_benchmark_readme.py`. The unit doc test tells you when
  the block is right.
- **PR-1 and PR-3 change the counts** (PR-1: 43 tests, 35 quality checks). Whichever lands
  after this PR regenerates the README with the script. `test_benchmark_docs.py` fails until
  that is done, which is the point of this PR.
- Suggested order: PR-1, PR-2, PR-3, PR-4, PR-5, PR-6, PR-9, PR-10, #55, then this PR,
  regenerated last.

## Test plan

- `uv run pytest tests/unit/docs/test_readme_truth.py tests/integration/interview/test_benchmark_docs.py`
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`, `alembic upgrade head`, `alembic check`.
