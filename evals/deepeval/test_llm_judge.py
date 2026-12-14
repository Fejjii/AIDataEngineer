"""Opt-in DeepEval judging of the product's LLM-shaped outputs (faithfulness, correctness).

Never part of the merge gate: ``pytest`` collects only ``tests/``, and this module
skips itself unless ``AIDE_EVAL_JUDGE_API_KEY`` is set. Setting the key makes real,
billed judge calls. How to run it: tests/e2e/golden/README.md, "DeepEval suite".
"""

from __future__ import annotations

import os
from typing import Any

import pytest
from tests.e2e.llm_eval_cases import EvalCase, all_cases

JUDGE_KEY_ENV = "AIDE_EVAL_JUDGE_API_KEY"
JUDGE_MODEL_ENV = "AIDE_EVAL_JUDGE_MODEL"
DEFAULT_JUDGE_MODEL = "claude-opus-5-5"
THRESHOLD = 0.7

if not os.environ.get(JUDGE_KEY_ENV):
    pytest.skip(f"{JUDGE_KEY_ENV} is not set; LLM-judge evals are opt-in", allow_module_level=True)

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
deepeval = pytest.importorskip("deepeval", reason="run with: uv run --with deepeval==4.3.7")

from deepeval.metrics import FaithfulnessMetric, GEval  # noqa: E402
from deepeval.models import AnthropicModel  # noqa: E402
from deepeval.test_case import LLMTestCase, SingleTurnParams  # noqa: E402

pytestmark = pytest.mark.deepeval
CASES = {case.case_id: case for case in all_cases()}


def _judge() -> Any:
    return AnthropicModel(
        model=os.environ.get(JUDGE_MODEL_ENV, DEFAULT_JUDGE_MODEL),
        api_key=os.environ[JUDGE_KEY_ENV],
    )


def _test_case(case: EvalCase) -> Any:
    return LLMTestCase(
        input=case.input,
        actual_output=case.actual_output,
        expected_output=case.expected_output,
        retrieval_context=list(case.retrieval_context),
    )


def _correctness() -> Any:
    return GEval(
        name="Correctness",
        criteria=(
            "Judge whether the actual output delivers what the expected output describes. "
            "Penalise missing or contradicting facts, a wrong grain, wrong deduplication, "
            "or answering a different request than the input."
        ),
        evaluation_params=[
            SingleTurnParams.INPUT,
            SingleTurnParams.ACTUAL_OUTPUT,
            SingleTurnParams.EXPECTED_OUTPUT,
        ],
        model=_judge(),
        threshold=THRESHOLD,
        async_mode=False,
    )


@pytest.mark.parametrize("case_id", [c for c, case in CASES.items() if case.expect_pass])
def test_faithfulness(case_id: str) -> None:
    metric = FaithfulnessMetric(threshold=THRESHOLD, model=_judge(), async_mode=False)
    metric.measure(_test_case(CASES[case_id]))
    assert metric.is_successful(), f"score={metric.score} reason={metric.reason}"


@pytest.mark.parametrize("case_id", list(CASES))
def test_correctness(case_id: str) -> None:
    case = CASES[case_id]
    metric = _correctness()
    metric.measure(_test_case(case))
    verdict = f"score={metric.score} reason={metric.reason}"
    if case.expect_pass:
        assert metric.is_successful(), verdict
    else:
        assert not metric.is_successful(), "negative control passed the judge: " + verdict
