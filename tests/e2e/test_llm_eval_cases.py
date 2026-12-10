"""Keep the DeepEval inputs buildable in the normal suite, without any judge call."""

from __future__ import annotations

import pytest
from tests.e2e.llm_eval_cases import all_cases

from aide.llm.replay import recorded_payload
from aide.quality.interview import evaluate_interview_quality

pytestmark = pytest.mark.e2e_golden


def test_every_eval_case_has_output_expectation_and_context() -> None:
    cases = all_cases()
    assert [case.case_id for case in cases] == [
        "propose_model_design",
        "generate_sql_query",
        "interpret_requirement",
        "interpret_requirement_off_scope",
    ]
    for case in cases:
        assert case.input and case.actual_output and case.expected_output
        assert case.retrieval_context
    assert [case.expect_pass for case in cases] == [True, True, True, False]


def test_off_scope_negative_control_really_ignores_the_request() -> None:
    """The F-H2 control only means something while the replay ignores the request."""
    off_scope = all_cases()[-1]
    assert "order_amount = SUM(AMOUNT)" in off_scope.actual_output


@pytest.mark.xfail(
    strict=True,
    reason="E2E-2 (new, no fix PR): the recorded ModelDesign mart grain omits currency, "
    "while the generated mart and the quality gate use customer x day x currency",
)
def test_recorded_mart_grain_matches_the_built_mart_grain() -> None:
    design = recorded_payload("propose_model_design", {})
    mart = next(m for m in design["models"] if m["name"] == "mart_customer_revenue_daily")
    executed: list[str] = []

    class _Recorder:
        def fetchone(self) -> tuple[int]:
            return (0,)

    def execute(sql: str) -> _Recorder:
        executed.append(sql)
        return _Recorder()

    evaluate_interview_quality(execute, required_models=())
    grain_sql = next(sql for sql in executed if "HAVING COUNT(*) > 1" in sql)
    assert "currency" in grain_sql
    assert mart["grain"] == ["customer_sk", "date_day", "currency"]
