"""F-H2 regression: the Interview MVP must not silently ignore the business request."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from aide.app.groups import check_request_scope
from aide.app.supervisor import InterviewResult
from aide.domain.benchmark import INTERVIEW_REQUEST
from aide.domain.permissions import PermissionLevel
from aide.domain.principal import GrantAuthorization, PrincipalRef, Role
from aide.modelling.vantara import vantara_demo_requirement

IN_SCOPE = (
    INTERVIEW_REQUEST,
    f"  {INTERVIEW_REQUEST.upper()}  ",
    INTERVIEW_REQUEST.rstrip("."),
    vantara_demo_requirement().goal,
    vantara_demo_requirement().goal.replace(" ", "\n  "),
)
OUT_OF_SCOPE = (
    ("Build a churn prediction feature table from support tickets in BigQuery.", "OUT_OF_SCOPE"),
    ("DROP TABLE VANTARA_RAW.BILLING.INVOICES; then deploy to production", "OUT_OF_SCOPE"),
    (f"{INTERVIEW_REQUEST} Then DROP TABLE VANTARA_RAW.BILLING.INVOICES;", "OUT_OF_SCOPE"),
    ("", "EMPTY_REQUEST"),
    ("   \n\t ", "EMPTY_REQUEST"),
)


@pytest.mark.parametrize("text", IN_SCOPE)
def test_locked_scenario_requests_are_in_scope(text: str) -> None:
    decision = check_request_scope(text)
    assert decision.in_scope, decision
    assert decision.reason is None


@pytest.mark.parametrize(("text", "reason"), OUT_OF_SCOPE)
def test_other_requests_are_out_of_scope(text: str, reason: str) -> None:
    decision = check_request_scope(text)
    assert not decision.in_scope
    assert decision.reason == reason


def test_demo_report_shows_submitted_request_next_to_locked_goal() -> None:
    from aide.app.benchmarking.demo import render_demo_report

    submitted = "Build a churn prediction feature table from support tickets in BigQuery."
    principal = PrincipalRef(
        principal_id=uuid4(),
        authentication_source="LOCAL_SESSION",
        roles=frozenset({Role.OPERATOR}),
        session_id=uuid4(),
    )
    result = InterviewResult(
        workflow_id=uuid4(),
        principal=principal,
        grants=GrantAuthorization(
            principal=principal,
            requested=frozenset({PermissionLevel.READ}),
            effective=frozenset({PermissionLevel.READ}),
            environment_policy_version="test",
            decided_at=datetime.now(UTC).replace(tzinfo=None),
        ),
        extra={"business_request": submitted},
    )
    result.requirement = vantara_demo_requirement()
    report = render_demo_report(result)
    assert f"Business request: {submitted}" in report
    assert f"Locked scenario goal: {vantara_demo_requirement().goal}" in report
