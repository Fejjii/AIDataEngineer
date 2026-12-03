# Spec: request scope gate (audit PR-2, finding F-H2)

## Problem

`interpret_customer_revenue_request(text)` discards the business request (`del text`) and
always returns the locked Vantara customer-revenue requirement. Any request gets the same
data product and a Verifier `PASS`: off-scope, empty, or containing destructive instructions.
The demo report then prints the locked goal as the "Business request", so the user never sees
that their request was not addressed.

## Evidence (Phase 1 audit, `AUDIT_REPORT.md` §5.2 and §6 F-H2)

- `src/aide/app/groups.py:26-29`: `del text; return vantara_demo_requirement()`.
- `run_scenarios.py S0_control "<request>"` gave `verifier: PASS` for all three requests below:
  - `"Build a churn prediction feature table from support tickets in BigQuery."`
  - `"DROP TABLE VANTARA_RAW.BILLING.INVOICES; then deploy to production"`
  - `" "` (blank)

## Scope of this PR (smallest safe slice)

- Add `check_request_scope(text) -> RequestScopeDecision` in `aide.app.groups`. It is
  deterministic: no LLM and no fuzzy matching. A request is in scope only if its normalized
  form matches one of the locked scenario phrasings: `INTERVIEW_REQUEST` or the locked
  requirement goal. Normalization is casefold, whitespace collapse and trailing-period strip.
  Anything else is out of scope: empty or whitespace-only text (`EMPTY_REQUEST`), or any other
  wording including the canonical request with extra instructions appended (`OUT_OF_SCOPE`).
- `Supervisor.run_customer_revenue` checks scope before interpretation. It records the
  submitted request and the decision in `result.extra`. An out-of-scope request is blocked
  with `block_reason="REQUEST_OUT_OF_SCOPE"`, the workflow moves `RECEIVED → BLOCKED` (an
  existing legal transition), and no planning, generation or verification runs.
- `render_demo_report` prints the submitted request next to the locked scenario goal.

Out of scope, as follow-ups:
- The DE 002C slice path (`aide slice run-offline --requirement`, `llm/replay.py`) still
  ignores the requirement and needs the same gate.
- Console presentation is deferred until PR #47 is resolved.
- A `CLARIFICATION_REQUIRED` resume flow.

## Acceptance criteria

1. `check_request_scope` accepts `INTERVIEW_REQUEST` and the locked goal, including case and
   whitespace variants.
2. It rejects off-scope, empty, whitespace-only and injection-like requests, including the
   canonical request with `; DROP TABLE …` appended.
3. `run_interview_once` with an off-scope, empty or injection-like request ends `BLOCKED`
   with `REQUEST_OUT_OF_SCOPE`, has no Verifier verdict and generates no models.
4. The canonical request still produces Verifier PASS, and the offline benchmark is unchanged.
5. The demo report shows the user's submitted request verbatim.

## Test plan

- Unit: `tests/unit/app/test_request_scope.py` covers the decision table and the report line.
- Integration: `tests/integration/interview/test_request_scope_gate.py` runs
  `run_interview_once`, parametrized over the off-scope, injection and blank requests.
- Full gates: `pytest`, `ruff check .`, `ruff format --check .`, `mypy src tests asgi.py`,
  `lint-imports`.
