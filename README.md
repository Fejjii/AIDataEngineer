<h1 align="center">Data Pilot AI</h1>

<p align="center">
<a href="https://github.com/Fejjii/AIDataEngineer/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Fejjii/AIDataEngineer/actions/workflows/ci.yml/badge.svg?branch=main"></a>
<img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
<img alt="Snowflake" src="https://img.shields.io/badge/Snowflake-29B5E8?logo=snowflake&logoColor=white">
<img alt="dbt Core" src="https://img.shields.io/badge/dbt%20Core-1.11-FF694B?logo=dbt&logoColor=white">
<img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white">
<img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white">
<img alt="sqlglot" src="https://img.shields.io/badge/sqlglot-SQL%20parsing-555555">
<img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white">
</p>

<p align="center"><b>A controlled workflow that builds, tests and repairs dbt pipelines, with stored evidence for every step.</b></p>

---

## What it is

Data teams spend hours on repetitive work and on fixing broken pipelines: finding the
right tables, writing models and tests, then tracing a renamed column through a failed
build. I built Data Pilot AI to run that loop on top of tools companies already use,
Snowflake and dbt, and to keep evidence for every step.

For one locked customer-revenue scenario, it pins a snapshot of the warehouse, builds and
tests the dbt project, detects a schema break, repairs it once and hands back an evidence
pack with a `PASS` or `FAIL` verdict. It is a controlled workflow on purpose, not a
free-roaming agent. Every workflow tool call to Snowflake or dbt passes a policy check,
and code, not a model, decides `PASS` or `FAIL`.

Data Pilot AI is not a SQL chatbot and not a warehouse replacement. It is a **governed
executor** of typed capabilities. In this MVP the model design is recorded and validated
by code; deterministic code decides, executes and records.

| | What to look at |
| --- | --- |
| 🛡️ **Governance** | One gateway for every workflow call to Snowflake or dbt, and a deny-by-default policy engine with 19 deny rules: [`src/aide/app/gateway.py`](src/aide/app/gateway.py), [`src/aide/policy/`](src/aide/policy/) |
| 🔧 **Bounded repair** | One allowed fix type, hard limits in code, and a syntax-tree diff with 25 block reasons: [`src/aide/repair/`](src/aide/repair/), [`src/aide/domain/repair.py`](src/aide/domain/repair.py) |
| ✅ **Verification** | A read-only verifier with 22 checks that cannot import any code that executes or writes: [`src/aide/verification/`](src/aide/verification/) |
| 🧪 **Testing** | 648 tests passing in CI, 48 evaluation scenarios (47 passed), and a correctness check that caught a real double-counting bug: [`docs/evaluation/`](docs/evaluation/) |

More about me and my other projects: [www.sofienfejji.com](https://www.sofienfejji.com)

---

## Demo workflow

The MVP turns one business request into a verified development data product.

```mermaid
flowchart TB
  BR["Business Request"] --> DT["Digital Twin"]
  DT --> EC["Estate Context"]
  EC --> SV["Supervisor"]
  SV --> GW["Governed Tool Gateway"]
  GW --> SX["Snowflake and dbt"]
  SX --> TQ["Tests and Quality"]
  TQ --> SD["Schema Drift"]
  SD --> DG["Diagnosis"]
  DG --> RP["Bounded Repair"]
  RP --> RV["Revalidation"]
  RV --> IV["Independent Verifier"]
  IV --> EB["Evidence Bundle"]
```

What that loop actually does:

1. Accept a customer-revenue request against the synthetic Vantara estate.
2. Capture and pin an immutable Digital Twin snapshot.
3. Assemble bounded, grant-filtered estate context.
4. Generate and run the dbt data product in workflow-scoped `AIDE_DEV` objects.
5. Inject `INVOICE_STATUS` → `STATUS` on `BILLING.INVOICES`.
6. Detect `SCHEMA_MISMATCH`, apply one allow-listed column-reference repair, and revalidate.
7. Let a read-only Independent Verifier score the drift-repair evidence pack. The verdict is `PASS` or `FAIL`.

---

## Architecture

Control plane and data plane stay separate. External tools stay replaceable. Verification
cannot change the workflow it scores. PostgreSQL is the only control-plane store.

```mermaid
flowchart TB
  subgraph CP["Control Plane"]
    SV["Deterministic Supervisor"]
    TW["Enterprise Data Digital Twin"]
    EC["Bounded Estate Context"]
    PE["Policy Engine"]
    GW["Governed Tool Gateway"]
  end

  subgraph DP["Data Plane"]
    RAW["VANTARA_RAW inspection"]
    DEV["Workflow-scoped AIDE_DEV"]
  end

  subgraph EXT["External Tools"]
    SF["Snowflake"]
    DBT["dbt Core"]
  end

  subgraph VER["Verification"]
    QT["dbt tests and Quality Engine"]
    IV["Read-only Independent Verifier"]
  end

  subgraph PER["Persistence"]
    PG[("PostgreSQL 16")]
    EV["Immutable evidence bundle"]
  end

  SV --> TW
  TW --> EC
  EC --> SV
  SV --> PE
  PE --> GW
  GW --> SF
  GW --> DBT
  SF --> RAW
  SF --> DEV
  DBT --> DEV
  GW --> QT
  QT --> IV
  SV --> PG
  TW --> PG
  GW --> PG
  IV --> EV
  EV --> PG
```

| Plane | Responsibility | MVP fact |
|---|---|---|
| Control plane | Plan, authorize, dispatch, bound repair | Deterministic Supervisor; no multi-agent framework |
| Data plane | RAW inspection and DEV writes | RO reads RAW; RW writes only workflow-scoped `AIDE_DEV` |
| External tools | Warehouse and transformation | Snowflake and dbt Core only |
| Verification | Tests, quality, verdict | Independent Verifier scores the evidence pack; it has no connector or workflow-write access |
| Persistence | Twin, intents, audit, evidence | PostgreSQL 16; append-only evidence manifest |

Every workflow connector action enters the Governed Tool Gateway: validate → policy →
persist intent → execute → reconcile ambiguous side effects → persist evidence.
Credentialed validation may inspect Snowflake grant metadata directly, and live cleanup may
drop that workflow's DEV schemas directly. Neither call is product workflow execution.

```mermaid
sequenceDiagram
  participant SV as Supervisor
  participant GW as Governed Tool Gateway
  participant DBT as dbt Core
  participant SF as Snowflake DEV
  participant RP as Repair validator
  participant IV as Independent Verifier

  SV->>GW: generate, compile, execute, test
  GW->>DBT: DEV-only dispatch
  DBT->>SF: workflow-scoped objects
  Note over SV: Inject INVOICE_STATUS to STATUS
  SV->>GW: detect SCHEMA_MISMATCH
  SV->>RP: allow-listed column reference only
  RP-->>SV: one patch applied
  SV->>GW: recompile, rerun, revalidate
  IV->>IV: read-only PASS or FAIL
  IV-->>SV: evidence bundle
```

Key design choices:

- **A state machine, not a tool loop.** The Supervisor walks 20 workflow states with a
  table of legal transitions ([`src/aide/domain/states.py`](src/aide/domain/states.py)).
  I chose a custom state machine over LangGraph, LangChain, CrewAI or AutoGen
  ([DE-ADR-009](docs/adr/DE-ADR-009-custom-orchestration.md)).
- **Policy before execution.** The policy engine answers allow, require approval or deny,
  with 19 deny rules and 23 reason codes. Each decision is stored with its reason.
- **Least privilege.** Two Snowflake roles: `AIDE_DEV_RO` can only read allow-listed RAW and
  DEV objects, `AIDE_DEV_RW` can only create workflow-scoped objects in `AIDE_DEV`. Both sign
  in with a key pair.
- **Module boundaries in CI.** 13 import-linter contracts, for example "Independent verifier
  cannot import execution or writers" ([`pyproject.toml`](pyproject.toml)).

---

## MVP capabilities

Implemented on `main` (MVP001 to MVP004). This is what the repository actually runs.

| Capability | Implemented |
|---|---|
| Enterprise Data Digital Twin in PostgreSQL | Yes: Snowflake schema metadata and accepted drift evidence, pinned in a snapshot |
| Pinned twin snapshot and bounded estate context | Yes: one snapshot per workflow; grant-filtered; no source rows in reasoning context |
| Deterministic Supervisor | Yes: application workflow, not an open agent loop |
| Governed Tool Gateway | Yes: sole execution path for workflow actions to Snowflake and dbt |
| Deterministic modelling engine | Yes: validates a recorded design against objective signals |
| Bounded dbt generation and DEV execution | Yes: the recorded 21-model customer-revenue project, executed in workflow-scoped DEV |
| dbt tests, quality checks, and reconciliation | Yes: generated dbt tests, model presence, mart checks, and fact-to-mart sums |
| Schema-drift detection | Yes: `INVOICE_STATUS` → `STATUS` |
| Bounded automatic repair | Yes: one allow-listed SQL column-reference correction |
| Read-only Independent Verifier | Yes: deterministic `PASS` / `FAIL` on the drift-repair evidence pack |
| Immutable evidence bundle | Yes: 29 required sections, content digests, 100% completeness gate |
| Offline deterministic benchmark | Yes: two equivalent runs; no LLM judge |
| Operator console | Yes: authenticated server-rendered pages for the one fixed scenario ([docs](docs/ops/OPERATOR_CONSOLE.md)) |
| Credential-gated Snowflake live smoke | Yes: governed path; missing secrets exit `2`, not a weakened test |

**Not implemented.** Do not read vendor names in architecture docs as shipping connectors.

| Connector / surface | Status |
|---|---|
| Databricks | Future connector extension |
| Microsoft Fabric | Future connector extension |
| Airflow | Future connector extension |
| BigQuery | Future connector extension |
| GitHub delivery / pull requests | Designed in V1 docs; **not** in the MVP |
| Generic request UI | Designed in V1 docs; **not** in the MVP |
| Live LLM provider | Designed ([DE-ADR-017](docs/adr/DE-ADR-017-llm-abstraction.md)); the MVP replays recorded structured responses |
| Production or staging deploy | Disabled |
| Generic unbounded agent loop | Explicitly out of scope |

---

## Results

Two sources, both on the offline scenario `interview_mvp_customer_revenue_schema_drift`:

- **CI run [38453510918](https://github.com/Fejjii/AIDataEngineer/actions/runs/38453510918)**
  on `main` (commit `19435af`, 13 Oct 2026), step "Pytest full suite".
- **Recorded benchmark run** of 15 Sep 2026:
  [`docs/agent/runs/MVP004/MVP004-SESSION-20260915T103100Z-bc01a0a49e.md`](docs/agent/runs/MVP004/MVP004-SESSION-20260915T103100Z-bc01a0a49e.md).

| Metric | Value | Source |
|---|---:|---|
| Relevant source tables analyzed | 10 | Recorded run |
| dbt models required by the scenario | 21 | [`src/aide/modelling/constants.py`](src/aide/modelling/constants.py) |
| Governed tool calls, each with one policy evaluation | 36 | Recorded run |
| dbt tests executed (all passed) | 25 | CI run |
| Quality checks (all passed) | 33 | CI run |
| Detected incidents | 1 (`SCHEMA_MISMATCH`) | CI run |
| Automatic repairs | 1 | CI run |
| Evidence completeness | 100% | CI run |
| Independent Verifier verdict | `PASS` | CI run |
| Two runs equivalent after id and timestamp normalization | Yes | CI run |

The 25 dbt tests are the generated dbt tests (`not_null`). The 33 quality checks are 21
required-model presence checks plus mart, currency, duplicate and reconciliation checks
([`src/aide/quality/interview.py`](src/aide/quality/interview.py)). The 36 governed calls and
the 36 policy evaluations are one population: one policy evaluation is recorded for each
governed dispatch. The recorded run of 15 Sep 2026 reported 23 dbt tests and 25 quality
checks; later changes added tests and checks.

The historical manual-engineering estimate stays only in
[`docs/EVALUATION_STRATEGY.md`](docs/EVALUATION_STRATEGY.md) §4. It is not a measured result.

**Unavailable on the offline path, never invented:** LLM token cost, Snowflake credits,
financial ROI. Wall-clock duration is measured per host and is not a product SLA.

**Correctness beyond tests.** An independent check recomputes revenue from the source
fixtures. It caught a join on plan versions that fanned out: the mart showed 98,831,749.44
invoiced against a source line sum of 50,180,232.19. Details:
[`docs/evaluation/BUSINESS_CORRECTNESS_001.md`](docs/evaluation/BUSINESS_CORRECTNESS_001.md).

**Live Snowflake.** On a live account I ran the governed path (mapping, build, dbt tests,
quality, reconciliation) and verified the least-privilege grants. Profiling the 10-table
estate went from 385.0 s to 61.65 s with one reused read-only session instead of 129
connections
([run report](docs/agent/runs/LIVE_PROFILING_EFFICIENCY_002/LIVE_PROFILING_EFFICIENCY_002-SESSION-20260922T145337Z.md)).
The schema break, the repair and the verifier run offline only.

---

## How to run

PostgreSQL 16 or newer must be reachable at `AIDE_DATABASE_URL` or `AIDE_TEST_DATABASE_URL`.
Offline validation uses PostgreSQL 16. If neither variable is set, the CLI falls back to a
local default DSN (see [`src/aide/cli/interview.py`](src/aide/cli/interview.py)); export a
matching DSN if your role or password differs. Docker Compose uses `POSTGRES_USER` /
`POSTGRES_PASSWORD` from `.env.example`.

```bash
uv sync --frozen --all-groups
uv run alembic upgrade head
uv run aide interview demo
uv run aide interview benchmark
```

Docker Compose (one app + PostgreSQL 16, no Snowflake credentials): see
[`docs/ops/SYNTHETIC_CLOUD_DEMO.md`](docs/ops/SYNTHETIC_CLOUD_DEMO.md).

| Command | What you see |
|---|---|
| `uv run aide interview demo` | Human report of the 15-step closed loop, Independent Verifier verdict, evidence digest, determinism, final `PASS` or `FAIL`. Runs the scenario **twice**. Exit `0` only on `PASS`. |
| `uv run aide interview benchmark` | The same run plus the scorecard: drift, repair safety, tests, quality, reconciliation, verifier, evidence completeness, repeatability. |
| `uv run aide interview demo --json` | Machine-readable payload of the same result. |

The offline demo uses fake Snowflake and fake dbt (DuckDB). No vendor credentials are required.

Optional credentialed smoke (env **names** only; never paste values into chat):

```bash
uv run aide interview live-smoke
```

Requires `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER_RO`, `SNOWFLAKE_PRIVATE_KEY_RO`,
`SNOWFLAKE_USER_DEV`, `SNOWFLAKE_PRIVATE_KEY_DEV`, and `SNOWFLAKE_WAREHOUSE_DEV`.
Missing credentials exit `2` (`CREDENTIAL_GATED`). The test is not weakened. Live smoke
does not mutate `VANTARA_RAW` to recreate drift; the drift → repair → verifier loop is the
offline proof.

Full demo script: [`docs/INTERVIEW_DEMO.md`](docs/INTERVIEW_DEMO.md).

There is no public hosted demo at the moment. A synthetic hosted demo passed acceptance in
September 2026 ([`docs/evaluation/LIVE_ACCEPTANCE_001.md`](docs/evaluation/LIVE_ACCEPTANCE_001.md))
and is offline now.

---

## Tests and CI

One workflow ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), four jobs:

| Job | What it runs |
|---|---|
| Lint and types | `ruff check`, `ruff format --check`, `mypy` strict, `lint-imports` (13 contracts) |
| Secret scan | gitleaks |
| Tests and migrations | `alembic upgrade head`, `alembic check`, `pytest` against a `postgres:16` service |
| Docker build | Image build and Docker Compose smoke test |

On `main` the full suite reports **648 passed, 8 skipped**
([CI run 38453510918](https://github.com/Fejjii/AIDataEngineer/actions/runs/38453510918)).
The 8 skipped tests need live Snowflake or dbt credentials.

Run them locally:

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy src tests asgi.py
uv run lint-imports
uv run pytest
```

The evaluation scorecard ([`docs/evaluation/FINAL_QA_001.md`](docs/evaluation/FINAL_QA_001.md))
lists 48 scenarios, most of them adversarial (tampering, provenance, repeat repair, failure
injection): 47 `PASS`, 1 `NOT_TESTED` (the optional live least-privilege probe).

---

## Safety and governance

| Control | MVP behaviour |
|---|---|
| DEV only | Production and staging actions are disabled |
| RAW read boundary | `AIDE_DEV_RO` inspects `VANTARA_RAW`; `AIDE_DEV_RW` does not |
| No broad RAW DEV grant | Manifest-mediated dual load into workflow-scoped DEV sources |
| Policy before execution | Every gateway call persists a deterministic risk decision |
| Persisted intent | Dispatch intent, attempt, and fence are recorded before execute |
| Reconcile before retry | Ambiguous side effects are never blindly repeated |
| One automatic repair | Second class, broader AST diff, or failed revalidation blocks |
| Read-only Independent Verifier | Scores the drift-repair evidence pack; no gateway, connector, or workflow-write dependency |
| Evidence integrity | Missing or digest-mismatched required sections fail the verdict |
| Legacy demo routes | `POST /v1/sessions`, `POST /v1/workflows`, and `GET /v1/workflows/{workflow_id}/events` are the earlier DE002C slice. They are not registered unless `AIDE_LEGACY_ANONYMOUS_ROUTES=1`; the Docker image default is `0` |

Evidence is transactional application-audit immutability, not cryptographic tamper
evidence. That limitation is intentional and documented.

---

## Technology

| Layer | Choice |
|---|---|
| Language | Python 3.12 |
| Packaging | uv, committed `uv.lock` |
| Control-plane store | PostgreSQL 16 or newer, SQLAlchemy 2, Alembic |
| API | FastAPI: health and readiness, a token-gated demo endpoint, and the operator console |
| CLI | Typer (`aide interview …`) |
| Warehouse | Snowflake (real + deterministic fake) |
| Transformation | dbt Core 1.11 with `dbt-duckdb` offline and `dbt-snowflake` live |
| SQL safety | sqlglot parse / render / reparse |
| Quality | Deterministic Quality Engine; no LLM judge |
| Orchestration | Custom state machine; not LangGraph, LangChain, CrewAI, or AutoGen |

---

## Repository map

Start at this README, then the demo script, then architecture.

```text
AIDataEngineer/
├── README.md                 ← you are here
├── docs/
│   ├── INTERVIEW_DEMO.md     ← how to run and narrate the demo
│   ├── ARCHITECTURE.md       ← accepted architecture (MVP vs V1 design)
│   ├── MVP_SCOPE.md          ← implemented MVP boundary
│   ├── adr/                  ← architecture decision records
│   ├── evaluation/           ← FINAL-QA-001 scorecard and acceptance reports
│   ├── pivot/                ← PIVOT001 contract
│   └── agent/runs/           ← execution evidence (not the landing page)
├── src/aide/
│   ├── app/                  ← Supervisor, gateway, interview, benchmark
│   ├── twin/                 ← Digital Twin
│   ├── verification/         ← Independent Verifier and evidence bundle
│   ├── repair/               ← bounded repair
│   ├── connectors/           ← snowflake/ and dbt/ (real + fake)
│   ├── policy/               ← deterministic policy and SQL classifier
│   ├── modelling/            ← modelling engine
│   ├── generation/           ← bounded dbt generation
│   ├── quality/              ← quality and reconciliation
│   └── cli/                  ← aide interview demo | benchmark | live-smoke
├── synthetic/vantara/        ← deterministic Vantara fixtures
├── dbt/                      ← dbt project skeleton
└── tests/                    ← unit, integration, connector, evaluation, security, contracts
```

Reviewer path:

1. This README.
2. [`docs/INTERVIEW_DEMO.md`](docs/INTERVIEW_DEMO.md) (run and talk track).
3. [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and
   [`docs/pivot/PIVOT001_CONTRACT_BOUNDARY.md`](docs/pivot/PIVOT001_CONTRACT_BOUNDARY.md).
4. `src/aide/app/supervisor.py`, `src/aide/app/gateway.py`, `src/aide/verification/`.

Agent run reports under [`docs/agent/runs/`](docs/agent/runs/) are session evidence. They
are not the product introduction.

---

## Documentation index

| Document | Why open it |
|---|---|
| [Interview demo](docs/INTERVIEW_DEMO.md) | Commands, expected PASS criteria, live-smoke posture |
| [Synthetic cloud demo](docs/ops/SYNTHETIC_CLOUD_DEMO.md) | Compose + PostgreSQL packaging for remote synthetic runs |
| [Operator console](docs/ops/OPERATOR_CONSOLE.md) | Authenticated browser run of the fixed synthetic scenario |
| [MVP scope](docs/MVP_SCOPE.md) | Implemented boundary and hard limits |
| [Architecture](docs/ARCHITECTURE.md) | Accepted DE001 architecture; MVP vs V1 design |
| [PIVOT001 contract](docs/pivot/PIVOT001_CONTRACT_BOUNDARY.md) | Twin, gateway, repair, verifier, acceptance tests |
| [Evaluation](docs/evaluation/README.md) | Implemented scorecard, adversarial tests, FINAL-QA-001 |
| [Evaluation strategy](docs/EVALUATION_STRATEGY.md) | V1 evaluation design + labelled time baseline; not an `aide eval` CLI |
| [Execution flow](docs/EXECUTION_FLOW.md) | V1 worked example (broader than the MVP) |
| [Capability model](docs/CAPABILITY_MODEL.md) | Typed capabilities the orchestrator may invoke |
| [Connector architecture](docs/CONNECTOR_ARCHITECTURE.md) | Protocol, Snowflake/dbt, future kinds |
| [Data engineering map](docs/DATA_ENGINEERING_CAPABILITY_MAP.md) | Lifecycle taxonomy versus automation |
| [Permission model](docs/PERMISSION_MODEL.md) | Grants, policy, identities, repair bounds |
| [Quality strategy](docs/QUALITY_STRATEGY.md) | Deterministic checks; no LLM correctness judge |
| [Tech stack](docs/TECH_STACK.md) | Language, store, dbt, tooling decisions |
| [ADRs](docs/adr/README.md) | Architecture decision records |

---

## Current limitations

The MVP is intentionally narrow.

- One business scenario: Vantara customer revenue.
- One automatic repair class: allow-listed `INVOICE_STATUS` → `STATUS` column reference.
- Snowflake and dbt only; other vendors are future extensions.
- Production and staging are disabled.
- No live LLM: the model-design step replays a recorded design that code validates.
- The browser surface is the authenticated operator console for the one fixed scenario. There is no generic request UI.
- The CLI and the evidence report remain the non-browser interfaces.
- No generic agent loop, dynamic tool selection, or unbounded estate traversal.
- GitHub delivery and monitoring are out of scope.
- Live Snowflake smoke is credential-gated and does not run RAW drift or the Independent Verifier.
- Legacy DE002C session, workflow, and event routes are off unless `AIDE_LEGACY_ANONYMOUS_ROUTES=1`.
- Evidence is application-audit immutability, not cryptographic tamper evidence.

---

## Roadmap

Logical connector expansion after the MVP. **None of these are implemented.**

```text
Implemented today
  PostgreSQL control plane
  Snowflake
  dbt Core

Future connector extensions
  Databricks
  Microsoft Fabric
  Airflow
  BigQuery
  cloud platforms (object storage, additional warehouses)
  BI tooling (semantic / dashboard metadata)
```

Adding a warehouse or transformation platform is a connector plus tests. It is not a
rewrite of the Supervisor, policy, or the verifier.

---

## Why this matters

Most "AI data engineer" demos generate SQL. This repository shows a **control plane**:
pinned estate context, least-privilege identities, a policy gateway, one bounded repair,
and an independent verifier that cannot mark its own homework.

