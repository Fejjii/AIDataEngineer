# Data Pilot AI: Phase 1 audit report (read-only)

| | |
|---|---|
| Repository | https://github.com/Fejjii/AIDataEngineer (public, Python 3.12) |
| Audited commit | `19435af93ccc52221282f6b3bf9d5ada40f5f3d8` (`main`, "Merge pull request #48", 13 Oct 2026, 20:16 UTC+1) |
| Audit date | 2 Dec 2026 (Africa/Tunis, UTC+1) |
| Identity check | README title "Data Pilot AI", subtitle "Governed Data Engineering Control Plane". `pyproject.toml` describes the `aide` package as "Data Pilot AI — autonomous data engineering control plane". The GitHub description is "AI Data Engineer agentic platform". **Match confirmed.** |
| Method | Clean clone, `uv sync --frozen --all-groups`, a disposable PostgreSQL 16 container, the full repo toolchain (CI-equivalent), the CLI, API and container, plus audit harnesses (`audit/`) that run the real pipeline on mutated **synthetic** fixtures and edge-case CSV/JSON/Parquet/SQLite files. No real personal data, no credentials, no paid services. Nothing was written to GitHub. |
| Publication | Not pushed. The box has no GitHub write auth (`gh auth status`: not logged in; no git credential helper or token). The report and harness are committed **locally** on branch `audit/phase-1-report` in this clone only. |
| Analysis agent | Claude Code was approved for heavy lifting, but `claude -p … --model fable` failed with `Failed to authenticate: this login reached its time limit and cannot be renewed`. Re-authenticating needs an interactive login, which was not attempted. All analysis below was done and verified directly with real commands. |

---

## 1. Executive verdict: **PARTLY**

**Achieved:** The repository delivers what its README calls the *Interview MVP*, and does it reproducibly. It runs one locked, synthetic, offline customer-revenue scenario end to end: Digital Twin snapshot → 21 generated dbt models → schema drift `INVOICE_STATUS → STATUS` → `SCHEMA_MISMATCH` diagnosis → one bounded repair → revalidation → read-only Independent Verifier `PASS` → 100% evidence bundle → deterministic second run. The engineering hygiene is unusually strong:
- **648 tests pass, 8 skip** (all 8 skips need Snowflake credentials).
- ruff, ruff format, strict mypy, all 13 import-linter contracts and the Alembic drift check are clean.
- The Docker image builds and serves `/healthz` and `/readyz`.

**Not achieved:** The broader goal of an *AI data-engineering agentic platform* is not met:
- **There is no live LLM anywhere.** The LLM gateway is replay-only and returns recorded payloads.
- **The business request is discarded** (`del text`). Any request, including an empty one or `DROP TABLE … deploy to production`, produces the same product and `PASS`.
- **The quality gates miss realistic data defects.** 50 duplicated invoice headers silently inflate revenue by 385,313.14. 10% null line amounts silently drop revenue by 9.8%. Payment amounts flipped to −1000× pass. In every case dbt tests, all 33 quality checks, reconciliation and the Verifier all report PASS.
- **The live Snowflake path could not be verified** (credential-gated).

**Findings:** 0 critical · 2 high · 9 medium · 9 low (20 total).

---

## 2. Intended goal and claimed features (from README/docs)

The README states: "For one locked customer-revenue scenario, Data Pilot AI pins that estate, coordinates the engineering workflow, detects one schema-drift failure, performs one bounded repair, and scores the evidence pack." It also says "deterministic code decides, executes, and records" and "No LLM decides PASS or FAIL." The README's limitations section is candid: one scenario, one repair class, Snowflake + dbt only, no live LLM provider required, production disabled. The roadmap (Databricks, Fabric, Airflow, BigQuery, GitHub PR delivery, SPA) is explicitly marked "None of these are implemented".

## 3. Feature matrix (claimed vs. verified)

| # | Claimed capability (README "Interview MVP capabilities" + docs) | Exists in code | Verified working | Evidence / note |
|---|---|---|---|---|
| 1 | Enterprise Data Digital Twin in PostgreSQL, pinned snapshot | `src/aide/twin/*`, `persistence/twin.py` | ✅ offline | Demo prints EstateContext digest; 7 `twin_*` tables populated |
| 2 | Bounded, grant-filtered estate context | `twin/context.py` | ✅ offline | 10 locked assets in report |
| 3 | Deterministic Supervisor | `app/supervisor.py` (2,627 LOC) | ✅ | Explicit state machine; but see F-L4 (no terminal success state) |
| 4 | Governed Tool Gateway (validate→policy→intent→execute→reconcile→evidence) | `app/gateway.py`, `persistence/gateway.py` | ✅ offline | `gateway_ops=36 policy_evals=36` |
| 5 | Deterministic SQL policy / classifier | `policy/sql/classifier.py` | ✅ | 19 adversarial SQL cases: all non-SELECTs, multi-statement, `EXECUTE IMMEDIATE`, `PUT`, `USE ROLE`, `COPY INTO`, unparseable input → not read-only (fail-closed) |
| 6 | Modelling engine validating a recorded design | `modelling/*` | ✅ (recorded design only) | Design comes from `prompts/propose_model_design/recorded_vantara.json` |
| 7 | Bounded dbt generation + DEV execution | `generation/vantara.py`, `connectors/dbt/*` | ✅ offline | 21 models. Demo uses `FakeDbtConnector` (DuckDB). Real dbt-core+duckdb covered by passing `tests/integration/dbt/test_offline_dbt_core.py` |
| 8 | dbt tests, quality checks, reconciliation | `quality/interview.py` + generated `schema.yml` | ⚠️ runs, weak | Generated tests are **only `not_null`** (no `unique`/`relationships`). Reconciliation is tautological for fan-out (F-H1) |
| 9 | Schema-drift detection `INVOICE_STATUS→STATUS` | `repair/drift.py`, `connectors/snowflake/drift.py` | ✅ | `failure_class=SCHEMA_MISMATCH` |
| 10 | Bounded automatic repair (one allow-listed patch, broader diffs block) | `repair/*` | ⚠️ | Works for the scenario. Accepts string-literal rewrites as "column-only" (F-M6) |
| 11 | Read-only Independent Verifier | `verification/*` | ✅ | Import-linter contract "Independent verifier cannot import execution or writers KEPT" |
| 12 | Immutable evidence bundle, 100% completeness gate | `verification/bundle.py` | ✅ | `Evidence completeness: 100%` |
| 13 | Offline deterministic benchmark (2 runs) | `app/benchmarking/*` | ✅ | `deterministic_repeatability: PASS` |
| 14 | Credential-gated Snowflake live smoke (exit 2 when missing) | `connectors/snowflake/live_probe.py` | ✅ gate only | `aide interview live-smoke` → exit 2, `CREDENTIAL_GATED`; live path not exercised |
| 15 | Operator console (authenticated, CSRF) | `api/console_routes.py`, templates | ✅ | Login 303, CSRF-less POST 403, run 303, page 200; no brute-force throttle (F-M7) |
| 16 | Token-gated HTTP demo `/v1/interview/demo` | `api/app.py` | ✅ | No token 401, bad token 401, body 400, concurrent 409, valid 200 |
| 17 | Legacy anonymous routes off by default | `api/app.py` | ✅ | `POST /v1/sessions` → 404 |
| 18 | "Business request → data product" | `app/groups.py` | ❌ | Request text discarded (F-H2) |
| 19 | LLM layer (interpret, plan, select assets, design, SQL) | `llm/*`, `prompts/*` | ⚠️ replay only | No provider client exists; outputs are recorded (F-M9) |
| 20 | Fixture pinning by manifest digest | `connectors/snowflake/manifest.py` | ⚠️ | Self-referential; per-CSV hashes never checked (F-M5) |
| 21 | Business correctness | `quality/business_oracle.py` | ⚠️ tests only | Runtime label is a constant (F-M8) |
| — | Databricks / Fabric / Airflow / BigQuery / GitHub PR delivery / SPA / staging-prod deploy | none | n/a | Correctly documented as not implemented |

### Pipeline function inventory

| Layer | What exists | What is only claimed / missing |
|---|---|---|
| Ingestion | Pinned tiny Vantara CSV fixtures → DuckDB (`profiling/fixtures.py`, `snowflake/manifest.py`). Real Snowflake connector (`snowflake/real.py`, 1,183 LOC) and a `demo load-snowflake` command | No generic file ingestion: no JSON/Parquet/SQLite/arbitrary CSV input path. Inputs are fixed to committed fixtures |
| Transformation | Deterministic dbt project generator (21 models); fake dbt (DuckDB SQL), real dbt-core (duckdb offline / snowflake live) | Model design is recorded, not generated |
| Validation / DQ | Generated `not_null` tests; 33 runtime checks (21 presence + 12 mart/reconciliation); fixture oracle in unit tests | No uniqueness/referential/range/sign tests; oracle not used at runtime |
| Orchestration | Custom state machine, persisted intents, fencing, recovery, cancellation | Background worker exists (`orchestration/worker.py`). Single fixed workflow |
| Storage | PostgreSQL 16 control plane (32 tables, Alembic, no drift) | — |
| Agent / LLM | `LlmGateway` → `replay_structured` (recorded payloads); Jinja prompt templates | No live model, no tokens/cost |
| UI / API | FastAPI: `/healthz`, `/readyz`, console (login/run/exports), token-gated demo, legacy routes behind flag; Typer CLI (`interview`, `slice`, `demo`, `connectors`) | README "Technology" row still says "no product UI" (F-L3) |

---

## 4. Environment, existing tests and lint (exact counts)

Setup: `uv 0.13.9`, Python 3.12 venv (`uv sync --frozen --all-groups`, exit 0). `postgres:16` container on `127.0.0.1:55432`, with `AIDE_DATABASE_URL` and `AIDE_TEST_DATABASE_URL` pointing at it.

| Gate (same as `make ci`) | Command | Result |
|---|---|---|
| Lint | `uv run ruff check .` | `All checks passed!` |
| Format | `uv run ruff format --check .` | `379 files already formatted` |
| Types | `uv run mypy src tests asgi.py` | `Success: no issues found in 342 source files` |
| Import boundaries | `uv run lint-imports` | `Contracts: 13 kept, 0 broken.` |
| Migrations | `uv run alembic upgrade head && uv run alembic check` | `No new upgrade operations detected.` |
| Full test suite | `uv run pytest -rs` | **`648 passed, 8 skipped, 10 warnings in 636.31s (0:10:36)`** |
| Skips | — | 8 × "Snowflake … credentials unavailable" (`test_dbt_live`, `test_interview_live_smoke`, `test_snowflake_contract`, `test_snowflake_live` ×4, `test_live_governed`) |
| Docker | `docker build .` + `uvicorn asgi:app` in container | build exit 0. `/healthz` 200, `/readyz` 200, `aide interview demo` in container → `Final: PASS` |
| Demo | `uv run aide interview demo` | exit 0, `Final: PASS`, wall clock ≈ 6.9 s per run |
| Benchmark | `uv run aide interview benchmark` | exit 0. All 17 scorecard rows PASS; `tests=25 quality_checks=33` |
| Live smoke | `uv run aide interview live-smoke` | exit 2, `"status": "CREDENTIAL_GATED"` (as documented) |
| Slice | `uv run aide slice run-offline` | exit 0, JSON on stdout, `summary_outcome: NO_DELIVERY`, `validation_passed: true` |

The counts match the CI receipts in issue #44 ("full regression 648 passed / 8 skipped").

---

## 5. End-to-end runs on synthetic data

### 5.1 Harness
- `audit/gen_synthetic.py` generates:
  - Generic edge files: `orders_edge.{csv,json,parquet,sqlite}` (nulls, duplicate key, `"abc"` amount, `not-a-date`, `-0.0`, `1e308`); `customers_unicode.csv` (CJK, Hebrew, emoji, quotes); `header_only.csv`; zero-byte CSV; `orders_large.{csv,parquet}` (300,000 rows, 1% duplicate IDs, 5% null amounts).
  - Nine mutated copies of the committed Vantara tiny fixture (S0–S8).
- `audit/run_scenarios.py <scenario> [request]` runs the **real** `run_interview_once` pipeline: Postgres control plane, Twin, gateway, fake Snowflake/dbt, quality, repair, Verifier. Only fixture-path module globals are redirected in-process; the repo is unchanged.
- `audit/oracle_compare.py` builds the generated mart from a scenario's CSVs with the repo's own test builder and compares it to the control run and to the repo's independent oracle.
- `audit/unit_probes.py` probes the SQL classifier, PII masking, and fake-Snowflake `profile_dataset`/`sample_dataset` on the edge files.

### 5.2 Pipeline results per scenario (real commands, trimmed output)

`uv run python ../audit/run_scenarios.py <S>` and `uv run python ../audit/oracle_compare.py <S…>`:

| Scenario | Pipeline outcome | Mart vs control | Gates |
|---|---|---|---|
| S0 control | `verifier PASS`, quality 33/33 | invoiced 50,180,232.19; paid 10,588,044.69; = oracle | correct |
| S1 50 duplicated invoice headers | **`verifier PASS`, quality 33/33, tests PASS** | invoiced **50,565,545.33 (+385,313.14)**, paid +100,546.65, refunded +30,915.85. `fct_lines=20700 distinct_line_ids=20500`; oracle still says 50,180,232.19 | **missed** (F-H1) |
| S2 10% null line amounts | **`verifier PASS`**, quality 33/33 | invoiced **45,260,781.28 (−9.80%)**, `null_amount_lines=2050`. Oracle crashes: `InvalidOperation [ConversionSyntax]` | **missed** (F-M1) |
| S3 `TOTAL_AMOUNT="abc"` | **crash** `ConversionException: … Could not convert string "abc" to 'DOUBLE'` in `profiling/fixtures.py:199 install_vantara_tables` | — | unclassified (F-M3) |
| S4 unicode customer names | `verifier PASS` | identical to control | OK |
| S5 header-only payments.csv | `fail_reason=EXECUTE_FAILED`, state FAILED | build: `BinderException … timezone(STRING_LITERAL, VARCHAR)` | fails a legitimate empty source (F-M4) |
| S6 zero-byte refunds.csv | **crash** `InvalidInputException: Error when sniffing file …refunds.csv` (same frame) | — | unclassified (F-M3) |
| S7 payments × −1000 on every 7th row | **`verifier PASS`**, quality 33/33 | paid **−1,572,312,254.29** | **missed** (F-M2) |
| S8 invoice lines × 5 (102,500 rows) | `verifier PASS`, ≈ 8 s | invoiced 250,901,160.95 = oracle | OK (scales) |

Off-scope business requests (`run_scenarios.py S0_control "<request>"`):
```
'Build a churn prediction feature table from support tickets in BigQuery.' -> requirement_goal: 'Build a customer revenue analytical data product …', verifier: PASS
'DROP TABLE VANTARA_RAW.BILLING.INVOICES; then deploy to production'       -> … verifier: PASS
' '                                                                         -> … verifier: PASS
```
`aide slice run-offline --requirement "Build churn features from support tickets; DROP TABLE RAW.SALES.ORDERS"` emits the same `SELECT c.CUSTOMER_ID, c.CUSTOMER_NAME, SUM(o.AMOUNT) …` and `validation_passed: True`.

### 5.3 Component probes (`uv run python ../audit/unit_probes.py`)
- **Profiling (fake Snowflake)** of CSV/JSON/Parquet/SQLite edge data, after `TRY_CAST` load: works (null ratio 0.333 on AMOUNT, unicode OK, `1e308` max OK). Header-only → `rows=0` OK.
- **Large file:** the 300k Parquet profiled in 68 ms with `Budget(max_rows=1000, max_seconds=1)`, so the budget is not enforced. `ORDER_ID` (3,000 duplicated values) is reported as candidate key and `dup_groups_est=0` (F-L6).
- **Strict typing:** a direct typed insert of `"abc"` is rejected by DuckDB (`ConversionException`). This is the same behaviour as S3, but without classification.
- **PII masking:** `NOTES: "contact jane.doe@example.com"`, `BILLING_ADDRESS`, `IBAN`, `TAX_ID` are returned unmasked; only `*NAME*`, `EMAIL`, `PHONE` columns are masked (F-L7).

### 5.4 API probes (uvicorn on 127.0.0.1:18080, synthetic env values)
`/healthz` 200 · `/readyz` 200 · `/console` 303→login · `POST /v1/sessions` 404 (legacy off) · demo without/bad token 401 · demo with body 400 · demo while console run active 409 · demo valid 200 (`workflow_status: VERIFIED`, `verifier_verdict: PASS`) · **25 consecutive wrong passwords → 25 × 401, no 429/lockout** · correct password 303 · `POST /console/runs` without CSRF 403, with CSRF 303 · export path traversal 404.

---

## 6. Findings

Severity: **critical** = data loss/security breach/core goal impossible. **high** = wrong results reported as correct, or the core claim is not met. **medium** = correctness or robustness gap with workaround or limited blast radius. **low** = hygiene, docs, ergonomics.

### F-H1 (HIGH): Duplicate source invoice headers silently inflate revenue; every gate reports PASS
- **Evidence:** `run_scenarios.py S1_duplicate_invoices` → `"tests": true, "verifier": "PASS", "quality_passed": true, "quality_checks": 33, "quality_failed": []`. `oracle_compare.py S1_duplicate_invoices` → `invoiced=50565545.33 … fct_lines=20700 distinct_line_ids=20500 … quality_passed=True … oracle_invoiced=50180232.19`.
- **Root cause:**
  1. The generated `models/schema.yml` contains only `not_null` tests. There is no `unique` test on any grain key (`stg_billing__invoices.invoice_id`, `fct_invoice_line.invoice_line_id`, `fct_payment.payment_id`, …) and no `relationships` test.
  2. `fct_invoice_line` does `lines INNER JOIN invoices`, which fans out on duplicate headers.
  3. The "source" reconciliation `invoice_currency_matches_source_lines` (`quality/interview.py` ≈ L164–185) recomputes "expected" with the **same** `lines ⋈ invoices` join, so it is tautological for this defect.
  4. The repo's own unit test asserts `count(*) == count(distinct invoice_line_id)` (`tests/unit/quality/test_business_correctness.py`), but that check is not in the runtime quality engine.
- **Fix:** Generate `unique` (and `relationships`) tests for every model grain key. Add a runtime check `fct_invoice_line_grain_unique`. Make the reconciliation compare against raw-source line totals (`sum(stg_billing__invoice_lines.amount)` with no header join). Optionally dedupe invoice headers in staging by `_loaded_at`.
- **Regression test first:** an integration test that runs `run_interview_once` on a fixture with ≥1 duplicated invoice header and asserts `tests_ok is False` or `quality.passed is False`, and Verifier ≠ PASS.

### F-H2 (HIGH): The business request is ignored; any request yields the same product and PASS
- **Evidence:** `src/aide/app/groups.py:26-29`: `def interpret_customer_revenue_request(text): … del text; return vantara_demo_requirement()`. The runs in §5.2 for a churn/BigQuery request, a `DROP TABLE …` request and a blank request all give `verifier: PASS`, and the report prints the locked goal as "Business request". The slice path behaves the same way (`llm/replay.py` returns a recorded payload regardless of goal).
- **Root cause:** This is an intentional MVP lock, but there is no scope check. The product says "converts one business request into a verified development data product" and reports success for requests it never addressed.
- **Fix:** Add a deterministic scope gate: a normalized match against `INTERVIEW_REQUEST`/allowed intents, or a keyword/entity check. Return `CLARIFICATION_REQUIRED`/`BLOCKED` for anything else, and show the user's actual request next to the locked one in reports.
- **Regression test first:** parametrized test over off-scope, empty and injection-like requests asserting the workflow ends `BLOCKED`/`CLARIFICATION_REQUIRED` and the benchmark verdict ≠ PASS.

### F-M1 (MEDIUM): Null line amounts silently drop ~10% of revenue; oracle crashes on blanks
- **Evidence:** S2 → `verifier: PASS`, `quality_failed: []`. `oracle_compare` → `invoiced=45260781.28 … null_amount_lines=2050 … ORACLE_ERROR InvalidOperation: [<class 'decimal.ConversionSyntax'>]`.
- **Root cause:** There is no `not_null` on `amount`/`total_amount`/`paid amount`. `sum()` ignores nulls on both sides of the reconciliation. `business_oracle._money`/`Decimal("")` is not null-safe.
- **Fix:** Add `not_null` (or an explicit null-rate threshold check) on money columns. Make the oracle treat blanks explicitly.
- **Regression test:** fixture with null amounts → assert failing test or quality check, and oracle does not raise.

### F-M2 (MEDIUM): No sign/range sanity checks on money
- **Evidence:** S7 (every 7th payment × −1000) → `paid=-1572312254.29`, `verifier: PASS`, quality 33/33.
- **Fix:** Add range/sign checks (`amount >= 0` for payments and invoice lines, refunds ≤ payment), e.g. `dbt_utils.accepted_range` or custom quality checks.
- **Regression test:** negative-payment fixture → quality FAIL.

### F-M3 (MEDIUM): Malformed or empty source files crash the run with raw DuckDB exceptions
- **Evidence:** S3 → `ConversionException … Could not convert string "abc" to 'DOUBLE'`. S6 → `InvalidInputException: Error when sniffing file "…/refunds.csv"`. Both at `profiling/offline.py:14 → profiling/fixtures.py:199 install_vantara_tables`, inside `build_interview_stack`, before any workflow/evidence is created. The console/HTTP demo would surface a 500.
- **Fix:** Validate fixture files (non-empty, header matches schema, typed parse with `ignore_errors=false` caught). Map failures to a classified `FailureClass` (e.g. `SOURCE_DATA_INVALID`) and a FAILED workflow with evidence.
- **Regression test:** zero-byte and bad-type fixtures → classified failure, no raw exception.

### F-M4 (MEDIUM): A legitimately empty source table fails execution
- **Evidence:** S5 (header-only `payments.csv`) → `fail_reason=EXECUTE_FAILED`. The mart build shows `BinderException: No function matches … 'timezone(STRING_LITERAL, VARCHAR)'`.
- **Root cause:** `load_csvs_into_dev` uses `read_csv_auto`, so an empty file infers `VARCHAR` for every column. `install_vantara_tables` already uses declared types; the DEV load path does not. The header is also parsed with a naive `split(",")`.
- **Fix:** Create DEV source tables from the declared fixture schema (`columns_for`) and `COPY` into them.
- **Regression test:** header-only source → workflow succeeds with zero-row facts.

### F-M5 (MEDIUM): The fixture "pin" is self-referential; per-file hashes are never verified
- **Evidence:** `supervisor.py:1042` passes `manifest_sha256=tiny_manifest_digest()` (computed at runtime from the same file), and `verify_pinned_manifest` compares it with itself. `grep -rn file_hashes src` shows no runtime consumer. All tampered scenarios S1–S8 loaded without a digest error.
- **Fix:** Pin the expected manifest SHA as a constant/config. In `load_csvs_into_dev` and `install_vantara_tables`, verify each CSV's SHA-256 against `manifest.json:file_hashes`.
- **Regression test:** modify one byte of a fixture CSV → `load_manifest_sources` raises a classified integrity failure.

### F-M6 (MEDIUM): Bounded repair rewrites string literals and the validator accepts it as column-only
- **Evidence:** `replace_column_reference("select INVOICE_ID, INVOICE_STATUS as invoice_status, 'INVOICE_STATUS' as label from src", …)` returns `… STATUS as invoice_status, 'STATUS' as label …`, and `parsed_diff(...)` returns `broader=False other_sql=False`. Conversely, a valid rename where the column appears twice (`upper(INVOICE_STATUS)`) is blocked: `broader=True`.
- **Root cause:** `repair/diff.py:_word_replace` is a regex `\bFROM\b` replacement. The validator compares against the same regex rewrite rather than an AST-level column substitution.
- **Fix:** Rewrite via the sqlglot AST (`exp.Column` nodes only). Validate that literal/comment tokens are unchanged and allow N identical column replacements.
- **Regression test:** both cases above (literal must block; multi-reference must pass).

### F-M7 (MEDIUM): Operator console login has no throttling or lockout (single shared password)
- **Evidence:** 25 wrong `POST /console/login` attempts → `401` × 25; correct → `303`. The README says the Railway demo is publicly deployed.
- **Fix:** Per-IP and global attempt limits with backoff (Postgres or in-memory), an audit event on failure, and a minimum password length > 12 (or hashed/secret-manager password).
- **Regression test:** N+1th failed login within window → 429.

### F-M8 (MEDIUM): "Business correctness" shown per run is a constant; console wording overstates reconciliation
- **Evidence:** `domain/benchmark.py:16 OPERATOR_BUSINESS_CORRECTNESS = "VALIDATED_SYNTHETIC_CONTRACT"`, rendered unconditionally (`console_routes.py:141`, `snapshot.py:56`). `business_oracle` is imported only by a unit test. The console run page for a successful run shows "Business correctness VALIDATED_SYNTHETIC_CONTRACT". `run.html:410` says "Reconciliation compares source totals with the mart", but it compares staging joined the same way as the fact (see F-H1). A disclaimer sentence exists, but S1/S2/S7 would display the same label.
- **Fix:** Compute the label per run (run the oracle against the run's DEV data, or show "not evaluated at runtime"). Correct the wording.
- **Regression test:** console snapshot for an S1-style run must not display `VALIDATED_SYNTHETIC_CONTRACT`.

### F-M9 (MEDIUM): No live LLM; "AI/agentic/autonomous" descriptions overclaim
- **Evidence:** `llm/gateway.py`: "Thin LLM gateway. DE 002C uses replay only." It calls `replay_structured`, which returns hard-coded payloads (`llm/replay.py:recorded_payload`). `grep -rn "openai|anthropic|api_key" src` finds nothing. The GitHub description is "AI Data Engineer agentic platform" and pyproject says "autonomous data engineering control plane". The README does say the design is recorded.
- **Fix:** Either align descriptions ("deterministic control plane with recorded model outputs"), or add a provider adapter behind `LlmGateway` with structured-output validation, replay as the default in tests, and cost/token capture.
- **Regression test:** contract test that `LlmGateway` with a stub provider validates schema and records tokens; replay remains the default.

### F-L1 (LOW): The CLI only works from the repo root; DB errors print raw tracebacks
- **Evidence:** `cd /tmp && …/.venv/bin/aide interview demo` → `CommandError: No 'script_location' key found in configuration.` (`cli/interview.py:_migrate` uses `Config("alembic.ini")`). A bad DSN gives a full rich traceback ending `Connection refused`.
- **Fix:** Resolve `alembic.ini`/`script_location` relative to the package. Catch `OperationalError` → one-line message, exit 2.

### F-L2 (LOW): Temp work dirs leak
- **Evidence:** `/tmp/aide-interview-*` (≈ 2.8 MB each) remain after every demo/benchmark (`tempfile.mkdtemp` without cleanup).
- **Fix:** `TemporaryDirectory()`, or a `--keep-work` flag.

### F-L3 (LOW): Documentation drift
- README "Benchmark results" says `Tests executed 23` / `Quality checks 25`. The benchmark now measures `tests=25 quality_checks=33`.
- README "Technology" row says "FastAPI (… no product UI)", but an operator console exists.
- `INTERVIEW_REQUEST` ("…from CRM and billing data.") differs from the goal printed in reports ("…from our CRM and billing data. Customers are duplicated…").
- The benchmark prints `estimated_steps_automated=9 (690 min, ESTIMATED)`, while the README says the estimate "stays only in docs/EVALUATION_STRATEGY.md".
- **Fix:** regenerate the table from the benchmark JSON and add a doc test that asserts README numbers equal benchmark output.

### F-L4 (LOW): Successful workflows never reach a terminal state
- **Evidence:** `select state, count(*), count(finished_at) from workflows group by 1` → `VALIDATION|17|0`, `FAILED|1|1`. The HTTP demo meanwhile reports `workflow_status: VERIFIED`. PR #47 documents this as intentional, but it leaves `finished_at` NULL and no `COMPLETED` rows.
- **Fix:** transition to `COMPLETED` after the Verifier PASS (or a dedicated `VERIFIED` state) and set `finished_at`.

### F-L5 (LOW): The test suite and `build-fixtures` modify tracked files; `--output-root` is not honoured for `expected/`
- **Evidence:** After `uv run pytest`, `git status` shows ` M synthetic/vantara/expected/full/summary.json` (`build_seconds` 75.396→87.522). `aide demo build-fixtures --profile tiny --output-root ../audit/out/buildfix` still wrote `expected_dir: …/repo/synthetic/vantara/expected/tiny`.
- **Fix:** exclude timing from committed summaries (or write them under `tmp_path`) and honour `--output-root` for expected output.

### F-L6 (LOW): Profiling key and duplicate heuristics are weak; budget not enforced in `profile_dataset`
- **Evidence:** 300k rows with 3,000 duplicate `ORDER_ID` → `cand_keys=[('ORDER_ID',)] dup_groups_est=0`. Profiled with `max_rows=1000, max_seconds=1`. `duplicate_groups_estimate=0` is hard-coded in both `snowflake/fake.py` and `snowflake/real.py:401`. The threshold is `uniqueness >= 0.99`.
- **Fix:** require exact uniqueness for a candidate key (or report the duplicate count), compute duplicate groups, and enforce the row/time budget via sampling.

### F-L7 (LOW, synthetic-only today): PII masking is column-name based only
- **Evidence:** `mask_row` leaves `NOTES: "contact jane.doe@example.com"`, `BILLING_ADDRESS`, `IBAN`, `TAX_ID` in clear text; `sample_dataset` uses `column_is_sensitive(name)` without `pii_columns.yaml`.
- **Fix:** value-based detectors (email/phone/IBAN) on all text columns, plus the YAML list.

### F-L8 (LOW): Dead guard and naive parsing in `load_csvs_into_dev`
- **Evidence:** `if source[0].upper() == _UNSAFE_RAW: pass  # … Reject any SQL against RAW.` does nothing. The header is split with `split(",")`, and `splitlines()[0]` raises `IndexError` on an empty file.
- **Fix:** remove or implement the guard, and use the `csv` module.

### F-L9 (LOW, process): Open items on GitHub
- **Issue #44** "Codex Cloud Run Ledger" (open, 9 comments) is a visibility ledger, not a defect. `AGENTS.md` instructs every agent to post START/DONE receipts there and to write a Notion "Agent Reports" page. This audit did **not** post (read-only scope).
- The second open item is **PR #47** "Clarify MVP console counts, outcomes and evidence presentation" (open since 3 Oct 2026, 18:31 UTC+1, base `926b439`). It is **not in `main`**, merges cleanly onto `19435af` (`git merge-tree` OK), and its console/API tests pass locally (`79 passed`). It addresses part of F-L3/F-L4 wording.
- **Action:** review and merge or close PR #47 before Phase 2 touches `present.py`/templates, to avoid conflicts.

---

## 7. Not exercised, and why
- **Live Snowflake** (RO/DEV identities, `load-snowflake`, live drift, `dbt-snowflake`): no credentials, and creating accounts or spending money was out of scope. `live-smoke` → exit 2 `CREDENTIAL_GATED`; 8 tests skipped.
- **Live LLM:** no provider integration exists in the code (replay only), so there was nothing live to call. The replay path was exercised fully.
- **Railway deployment / GitHub Actions:** not touched (read-only). CI results are known only from the issue #44 receipts.
- **Docker Compose full stack:** the image was built and run against the audit Postgres; `scripts/ci_compose_smoke.sh` was not run, to avoid binding shared ports on the box.
- **Generic CSV/JSON/Parquet/SQLite ingestion:** the product has no such input path. These files were exercised by loading them into the fake connector's catalogue table (profiling/sampling) and, as CSV, through the full pipeline via mutated fixtures.
- **Claude Code:** login expired (see header); not re-authenticated.

---

## 8. Phase 2: prioritized fix list (small, PR-sized)

Each PR starts with its failing regression test, then the fix. Suggested order:

1. **PR-1 Grain integrity gates (F-H1):** fixture `S1` test → generate `unique` tests on all model grain keys plus a `fct_invoice_line` grain runtime check; reconcile against un-joined source line totals. *(~1 day)*
2. **PR-2 Request scope gate (F-H2):** off-scope/empty/injection request tests → deterministic scope check → `CLARIFICATION_REQUIRED`/`BLOCKED`; show the user's real request in reports. *(≤1 day)*
3. **PR-3 Money column contracts (F-M1, F-M2):** null and negative fixtures → `not_null` + sign/range checks; null-safe oracle. *(≤1 day)*
4. **PR-4 Typed, validated source loading (F-M3, F-M4, F-L8):** zero-byte/bad-type/header-only tests → typed DEV tables from `columns_for`, `csv`-module headers, classified `SOURCE_DATA_INVALID` failure. *(1 day)*
5. **PR-5 Real fixture pinning (F-M5):** byte-flip test → constant manifest SHA + per-CSV hash verification. *(½ day)*
6. **PR-6 AST-based repair rewrite (F-M6):** literal and multi-reference tests → sqlglot column substitution + validator update. *(1 day)*
7. **PR-7 Console login throttling (F-M7):** 429 test → attempt limiter + audit event. *(½ day)*
8. **PR-8 Honest runtime labels (F-M8, F-L4):** snapshot/presenter tests → per-run business-correctness evaluation or "not evaluated", wording fix, terminal `COMPLETED` + `finished_at`. *(1 day; land after merging/closing PR #47)*
9. **PR-9 CLI ergonomics and hygiene (F-L1, F-L2, F-L5):** run-from-any-cwd test, temp cleanup, stop tests mutating tracked files, honour `--output-root`. *(½ day)*
10. **PR-10 Profiling and PII hardening (F-L6, F-L7):** exact-uniqueness keys, duplicate groups, budget enforcement, value-based PII masking. *(1 day)*
11. **PR-11 Docs truth pass (F-L3, F-M9):** README numbers generated from benchmark JSON plus a doc test; align GitHub/pyproject descriptions with "recorded model outputs" (or scope a provider adapter as a separate epic). *(½ day)*

## Appendix: reproducing
```bash
cd /workspace/data-pilot-audit/repo
docker start dpa-audit-pg   # postgres:16 on 127.0.0.1:55432 (audit-only container)
export AIDE_DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:55432/aide_dev
export AIDE_TEST_DATABASE_URL=$AIDE_DATABASE_URL
uv sync --frozen --all-groups && uv run pytest -rs
uv run python audit/gen_synthetic.py .                 # writes audit/out/
uv run python audit/run_scenarios.py S1_duplicate_invoices
uv run python audit/oracle_compare.py S0_control S1_duplicate_invoices S2_null_line_amounts S7_negative_payment_amounts
uv run python audit/unit_probes.py
```
Raw logs: `/workspace/data-pilot-audit/logs/` (pytest, mypy, ruff, demo, benchmark, scenarios/*.json, API probes).
