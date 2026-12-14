# ruff: noqa  -- audit harness (Phase 1), not product code
"""Run the offline Interview MVP once against a (possibly mutated) synthetic fixture tree.

Usage: python run_scenarios.py <scenario_name> [requirement text]
Only module-level fixture paths are redirected (in-process monkeypatch); the repo is not modified.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
name = sys.argv[1]
requirement = sys.argv[2] if len(sys.argv) > 2 else None
tiny = HERE / "out" / "fixtures" / name
pkg = HERE / "out" / "pkgroot" / name
(pkg / "fixtures").mkdir(parents=True, exist_ok=True)
link = pkg / "fixtures" / "tiny"
if not link.exists():
    link.symlink_to(tiny)

import aide.connectors.dbt.fake as dbt_fake  # noqa: E402
import aide.connectors.snowflake.manifest as manifest  # noqa: E402
import aide.profiling.fixtures as fixtures  # noqa: E402
import aide.quality.business_oracle as oracle  # noqa: E402

fixtures.TINY_FIXTURE_ROOT = tiny
manifest.PACKAGE_ROOT = pkg
manifest.TINY_MANIFEST_PATH = tiny / "manifest.json"
oracle.PACKAGE_ROOT = pkg
_orig = dbt_fake.tiny_fixture_csv_root
dbt_fake.tiny_fixture_csv_root = lambda *a, **k: tiny / "v1" / "csv"  # same layout as original

from aide.app.benchmarking.runner import run_interview_once  # noqa: E402
from aide.app.runtime import session_factory_from_url  # noqa: E402
from aide.domain.benchmark import INTERVIEW_REQUEST  # noqa: E402


async def main() -> dict:
    url = os.environ["AIDE_DATABASE_URL"]
    factory = session_factory_from_url(url)
    work = Path(tempfile.mkdtemp(prefix=f"aide-audit-{name}-", dir=str(HERE / "out")))
    out: dict = {"scenario": name, "orig_dbt_csv_root": str(_orig())}
    try:
        r = await run_interview_once(factory, work, requirement=requirement or INTERVIEW_REQUEST)
    except Exception as exc:  # record, don't hide
        out["exception"] = f"{type(exc).__name__}: {str(exc)[:600]}"
        tb = traceback.format_exc().splitlines()
        out["traceback_frames"] = [ln.strip() for ln in tb if "/repo/src/" in ln][-6:]
        return out
    q = r.quality
    out.update(
        requirement_goal=getattr(r.requirement, "goal", None),
        parse=r.parse_ok,
        compile=r.compile_ok,
        load=r.load_ok,
        execute=r.execute_ok,
        tests=r.tests_ok,
        failed=r.failed,
        fail_reason=r.fail_reason,
        blocked=r.blocked,
        block_reason=r.block_reason,
        parked=r.parked,
        park_reason=r.park_reason,
        failure_class=str(r.failure_class),
        repair_stage=r.repair_stage,
        verifier=(r.verifier.verdict.value if r.verifier else None),
        states=r.workflow_states[-4:],
    )
    if q is not None:
        d = q.model_dump(mode="json")
        checks = d.get("checks") or []
        out["quality_passed"] = d.get("passed")
        out["quality_checks"] = len(checks)
        out["quality_failed"] = [
            {k: c.get(k) for k in ("check_id", "name", "observed", "expected", "detail") if k in c}
            for c in checks
            if c.get("passed") is False
        ][:8]
    biz = {k: v for k, v in r.extra.items() if "business" in k.lower() or "oracle" in k.lower()}
    if biz:
        out["business"] = (
            json.loads(json.dumps(biz, default=str))[:1]
            if isinstance(biz, list)
            else {k: str(v)[:400] for k, v in biz.items()}
        )
    return out


print(json.dumps(asyncio.run(main()), indent=1, default=str))
