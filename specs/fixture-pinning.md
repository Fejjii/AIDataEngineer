# Spec: real fixture pinning (audit PR-5, finding F-M5)

## Problem

The tiny-fixture "pin" is self-referential, so it detects nothing:
- The supervisor builds `LoadManifestSourcesInput(manifest_sha256=tiny_manifest_digest())`
  from the manifest file at runtime.
- `verify_pinned_manifest` then hashes the same file and compares it with that value.
- `manifest.json` records a SHA-256 for every CSV (`file_hashes.csv.<version>.<path>`), but
  nothing at runtime reads them.

Any edit to a fixture CSV, or to the manifest itself, therefore loads without an integrity
error.

## Evidence (Phase 1 audit, `AUDIT_REPORT.md` §6 F-M5)

- `supervisor.py:1042` passes `manifest_sha256=tiny_manifest_digest()`.
- `grep -rn file_hashes src` finds no runtime consumer.
- All tampered scenarios S1–S8 loaded without a digest error.

## Scope of this PR

- `PINNED_TINY_MANIFEST_SHA256` is a committed constant in
  `aide.connectors.snowflake.manifest`, equal to the SHA-256 of the committed `manifest.json`.
  The supervisor's `load_manifest_sources` input and the live smoke probe both use it.
- `verify_fixture_csv(path, version)` checks one CSV:
  - it reads `file_hashes` from a manifest that first passed the pinned-digest check;
  - it hashes the CSV and compares;
  - on mismatch, or when the file is unknown to the manifest, it raises
    `FixtureIntegrityError` (`ValueError`, `failure_class = SOURCE_DATA_INVALID`).
- `load_csvs_into_dev` (DEV load, fake and real dbt) and `install_vantara_tables` (offline RO
  fake) verify every CSV before reading it.
- `FailureClass.SOURCE_DATA_INVALID` is added. The enum line is byte-identical to the one in
  PR-4 (`fix/typed-source-loading`), so the two PRs merge cleanly there.

## Acceptance criteria

1. The committed fixtures verify. `tiny_manifest_digest() == PINNED_TINY_MANIFEST_SHA256`,
   and the offline benchmark still PASSes.
2. Flipping one byte of a fixture CSV makes `load_csvs_into_dev` and `install_vantara_tables`
   raise `FixtureIntegrityError` with `failure_class == SOURCE_DATA_INVALID`.
3. Editing `manifest.json`, including rewriting a `file_hashes` entry to match a tampered CSV,
   makes `verify_pinned_manifest(PINNED_TINY_MANIFEST_SHA256)` fail, and per-file
   verification fails too.
4. The supervisor no longer derives the expected digest from the file at runtime.

## Merge order and interactions

- **Overlap with PR-4.** This PR changes the same `load_csvs_into_dev` and
  `install_vantara_tables` functions as PR-4 (`fix/typed-source-loading`). Merge PR-4 first,
  then rebase this PR. Both PRs call their check before any table is created.
- **Mutated-fixture tests.** The new regression tests in PR-1, PR-3 and PR-4 redirect the
  fixture root to a mutated tmp copy. Once this PR is merged they must also monkeypatch
  `manifest.PINNED_TINY_MANIFEST_SHA256` and the copied `manifest.json` hashes. The test-only
  helper `repin_fixture_tree(tiny_root, monkeypatch)` in `tests/fixture_pinning.py` does exactly
  that: it rewrites the copied manifest's per-CSV hashes, then monkeypatches the new manifest
  digest into every module that holds a copy of the pin (`synthetic.vantara.integrity`,
  `aide.connectors.snowflake.manifest`, `aide.app.supervisor` (the copy passed at the
  `load_manifest_sources` call) and `aide.connectors.snowflake.live_probe`). Nothing under `src`
  or `synthetic` references it. Recommended order: PR-1, PR-3,
  PR-4, then this PR, which adds `repin_fixture_tree` calls to those tests when it is rebased.
- **Regenerating fixtures.** If the tiny fixtures are rebuilt (`aide demo build-fixtures`),
  `PINNED_TINY_MANIFEST_SHA256` must be updated in the same commit. That is the point of the
  pin.

## Test plan

- Unit: `tests/unit/connectors/test_fixture_pinning.py`.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`.
