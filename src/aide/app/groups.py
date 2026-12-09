"""Interview MVP capability groups.

These are typed, tool-less functions. They are not principals, processes, agents,
or tool authorities. They cannot mutate workflow state or receive connector,
session, or gateway handles.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from aide.capabilities.io import (
    DiscoverAssetsOutput,
    ExcludedAsset,
    NodeRunResult,
    Plan,
    PlanPhaseInput,
    RequirementSpec,
    SelectedAsset,
    SelectRelevantAssetsOutput,
)
from aide.domain.benchmark import INTERVIEW_REQUEST
from aide.domain.failures import FailureClass
from aide.domain.sql import AssetRef
from aide.modelling.vantara import vantara_demo_requirement, vantara_selected_addresses
from aide.repair.propose import classify_execute_failure

RequestScopeReason = Literal["EMPTY_REQUEST", "OUT_OF_SCOPE"]
REQUEST_OUT_OF_SCOPE = "REQUEST_OUT_OF_SCOPE"
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class RequestScopeDecision:
    """Deterministic decision on whether a request matches the locked scenario."""

    in_scope: bool
    reason: RequestScopeReason | None


def _normalize_request(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip().rstrip(".").strip().casefold()


def _accepted_requests() -> frozenset[str]:
    return frozenset(
        _normalize_request(item) for item in (INTERVIEW_REQUEST, vantara_demo_requirement().goal)
    )


def check_request_scope(text: str) -> RequestScopeDecision:
    """Accept only the locked customer-revenue request phrasings.

    The Interview MVP builds exactly one locked data product. Any other request,
    including the locked request with extra instructions appended, is out of scope
    rather than silently replaced by the locked requirement.
    """
    normalized = _normalize_request(text)
    if not normalized:
        return RequestScopeDecision(in_scope=False, reason="EMPTY_REQUEST")
    if normalized in _accepted_requests():
        return RequestScopeDecision(in_scope=True, reason=None)
    return RequestScopeDecision(in_scope=False, reason="OUT_OF_SCOPE")


def interpret_customer_revenue_request(text: str) -> RequirementSpec:
    """Return the locked Vantara customer-revenue requirement for the Interview MVP."""
    del text
    return vantara_demo_requirement()


def plan_interview_phase(payload: PlanPhaseInput) -> Plan:
    """Materialize a recorded plan boundary. Supervisor owns the next templates."""
    return Plan(
        phase=payload.phase,
        tasks=(),
        phase_exit_criteria=("planning_boundary",),
        assumptions=("fixed Interview MVP workflow",),
    )


def propose_relevant_assets(
    discovered: DiscoverAssetsOutput,
    *,
    selected_addresses: tuple[tuple[str, str, str], ...] | None = None,
) -> SelectRelevantAssetsOutput:
    """Intersect discovery with the locked ten-table customer-revenue set."""
    wanted = selected_addresses or vantara_selected_addresses()
    wanted_set = {tuple(item) for item in wanted}
    selected: list[SelectedAsset] = []
    excluded: list[AssetRef] = []
    for asset in discovered.assets:
        if asset.address in wanted_set:
            selected.append(
                SelectedAsset(
                    asset=AssetRef(
                        connector_id=asset.connector_id,
                        address=asset.address,
                        kind=asset.kind,
                        platform_type=asset.platform_type,
                    ),
                    role="SOURCE",
                    reason="locked Interview MVP customer-revenue table",
                    confidence=1.0,
                )
            )
        else:
            excluded.append(
                AssetRef(
                    connector_id=asset.connector_id,
                    address=asset.address,
                    kind=asset.kind,
                    platform_type=asset.platform_type,
                )
            )
    return SelectRelevantAssetsOutput(
        selected=tuple(selected),
        excluded_notable=tuple(
            ExcludedAsset(asset=item, reason="outside locked Interview MVP table set")
            for item in excluded
        ),
    )


def classify_schema_mismatch(results: tuple[NodeRunResult, ...]) -> FailureClass | None:
    """Reliability group: classify SCHEMA_MISMATCH. Never applies a patch."""
    return classify_execute_failure(tuple(item.error_class for item in results))
