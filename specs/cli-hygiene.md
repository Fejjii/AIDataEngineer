# Spec: CLI ergonomics and hygiene (audit PR-9, findings F-L1, F-L2, F-L5)

## Problem

- **F-L1.** The CLI worked only from the repo root. `_migrate` built `Config("alembic.ini")`
  relative to the working directory, so `cd /tmp && aide interview demo` failed with
  `CommandError: No 'script_location' key found in configuration.` An unreachable database
  printed a full rich traceback.
- **F-L2.** Each `aide interview demo`/`benchmark` run left a `/tmp/aide-interview-*` work tree
  (about 2.8 MB) behind (`tempfile.mkdtemp` with no cleanup). The HTTP/console demo service did
  the same with `aide-interview-demo-*`.
- **F-L5.** `build_fixtures(..., output_root=...)` still wrote
  `synthetic/vantara/expected/<profile>/` inside the package. The test suite builds fixtures
  into temp roots, so every `pytest` run rewrote the tracked
  `synthetic/vantara/expected/*/summary.json` (`build_seconds` changes). `aide demo
  build-fixtures --output-root` did not honour the root for `expected/`.

## Scope of this PR

- New `aide.cli.database`:
  - `alembic_config(url)` resolves `script_location` from the installed package
    (`aide/persistence/alembic`). It reads the repo `alembic.ini` for logging only when one
    exists. Percent signs in the URL are escaped for ConfigParser.
  - `database_errors()` turns `sqlalchemy.exc.OperationalError` into one line on stderr,
    `error: cannot reach the control-plane database (<DriverError>); check AIDE_DATABASE_URL`,
    and exit code 2. The URL, and so any password, is never printed.
  - `interview demo|benchmark|live-smoke` and `slice run-offline` use it.
- Work trees use `tempfile.TemporaryDirectory`:
  - in the CLI demo, benchmark and live-smoke;
  - in `SyntheticInterviewDemoService.execute_benchmark` when no `work_root_factory` is
    injected (results are persisted to Postgres; the DuckDB/dbt tree is scratch);
  - in `run_credentialed_live_interview_smoke` when no `work_root` is passed.
- `build_fixtures` writes `expected/<profile>/` under `output_root` when one is given. Only
  the default build (no `output_root`) refreshes the committed files.

## Acceptance criteria

1. The installed `aide interview demo --json`, run from a directory outside the repo with
   `TMPDIR` pointed at an empty directory, exits 0 with `benchmark_verdict == "PASS"`. It
   leaves no `aide-*` entry in `TMPDIR` and no file in the working directory.
2. With an unreachable `AIDE_DATABASE_URL`, `interview demo`, `interview benchmark` and `slice
   run-offline` exit 2 with one line that mentions the database, no traceback and no password.
3. `build_fixtures(Profile.TINY, output_root=tmp)` and `aide demo build-fixtures --output-root
   tmp` put `expected_dir` under `tmp` and leave the committed `expected/tiny/summary.json`
   byte-identical.
4. After a full `pytest` run, `git status` shows no modified tracked file.

## Merge order

Independent of PR-1 to PR-6. Merge after PR-5. It does not touch the quality, fixture-loading
or repair code. Once merged, the "revert summary.json before each commit" step in the
handoff is no longer needed.

## Test plan

- Unit: `tests/unit/cli/test_cli_hygiene.py`.
- Integration (Postgres): `tests/integration/test_cli_any_cwd.py`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`, `alembic upgrade head`, `alembic check`, plus `git status` after `pytest`.
