"""Container ASGI entrypoint outside the `aide` package import graph."""

from __future__ import annotations

import os

from fastapi import FastAPI

from aide.api.app import create_app
from aide.api.demo_http import env_flag_enabled, parse_demo_token, resolve_http_demo
from aide.app.benchmarking.service import SyntheticInterviewDemoService
from aide.app.console.service import OperatorConsoleService
from aide.app.runtime import DatabaseReadiness, build_offline_stack, session_factory_from_url
from aide.app.sessions import LocalSessionService
from aide.app.text2sql import Text2SqlService


def _database_url() -> str:
    url = os.environ.get("AIDE_DATABASE_URL") or os.environ.get("AIDE_TEST_DATABASE_URL")
    if not url:
        msg = "AIDE_DATABASE_URL or AIDE_TEST_DATABASE_URL must be set"
        raise RuntimeError(msg)
    return url


def _csrf_secret() -> bytes:
    raw = os.environ.get("AIDE_CSRF_SECRET", "")
    if len(raw) < 32:
        msg = "AIDE_CSRF_SECRET must be at least 32 characters"
        raise RuntimeError(msg)
    return raw.encode()


def create_production_app() -> FastAPI:
    http_enabled = env_flag_enabled(os.environ.get("AIDE_SYNTHETIC_DEMO_HTTP"))
    demo_token = resolve_http_demo(
        http_enabled=http_enabled,
        token=parse_demo_token(os.environ.get("AIDE_SYNTHETIC_DEMO_TOKEN")),
    )
    factory = session_factory_from_url(_database_url())
    service = build_offline_stack(factory)
    sessions = LocalSessionService(factory, csrf_secret=_csrf_secret())
    demo = SyntheticInterviewDemoService(factory)
    interview_demo = demo if demo_token is not None else None
    console = OperatorConsoleService(
        factory,
        sessions=sessions,
        demo=demo,
        operator_password=os.environ.get("AIDE_OPERATOR_PASSWORD"),
    )
    return create_app(
        service,
        sessions=sessions,
        interview_demo=interview_demo,
        readiness=DatabaseReadiness(factory),
        demo_token=demo_token,
        legacy_anonymous_routes=env_flag_enabled(os.environ.get("AIDE_LEGACY_ANONYMOUS_ROUTES")),
        console=console,
        secure_session_cookie=env_flag_enabled(os.environ.get("AIDE_SESSION_COOKIE_SECURE")),
        text2sql=Text2SqlService(),
    )


app = create_production_app()
