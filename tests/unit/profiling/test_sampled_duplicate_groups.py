"""Griller round-2 C2: a sampled profile reports unknown duplicate groups, not zero."""

from __future__ import annotations

from typing import Any

import pytest

from aide.capabilities.io import ProfileDatasetInput, ProfileDatasetOutput
from aide.connectors.snowflake.fake import FakeSnowflakeConnector
from aide.domain.sql import AssetRef
from aide.modelling.evidence import asset_evidence
from aide.profiling.engine import profile_selected_assets


@pytest.mark.asyncio
async def test_sampled_profiles_carry_unknown_duplicate_groups_into_evidence(
    vantara_v2: FakeSnowflakeConnector,
    selected_assets: tuple[AssetRef, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = vantara_v2.profile_dataset

    async def sampled(payload: ProfileDatasetInput, context: Any) -> ProfileDatasetOutput:
        output = await original(payload, context)
        # What the fake returns for a table larger than the row budget.
        return output.model_copy(update={"sampled": True, "duplicate_groups_estimate": None})

    monkeypatch.setattr(vantara_v2, "profile_dataset", sampled)
    result = await profile_selected_assets(vantara_v2, selected_assets, fixture_version="v2")
    by_table = {profile.asset.address[-1]: profile for profile in result.profiles}
    # No exact full-table evidence for these tables: the count is unknown, not zero.
    assert by_table["INVOICES"].sampled
    assert by_table["INVOICES"].duplicate_groups_estimate is None
    assert asset_evidence(by_table["INVOICES"]).duplicate_groups_estimate is None
    # Exact full-table duplicate queries still count (CRM accounts by WEBSITE_DOMAIN).
    accounts = by_table["ACCOUNTS"]
    assert accounts.duplicate_groups_estimate is not None
    assert accounts.duplicate_groups_estimate > 0
