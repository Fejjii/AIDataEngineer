"""Plain-English question box: console page and JSON API over Text2SqlService."""

from __future__ import annotations

import re

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aide.api.app import create_app
from aide.app.console.service import OperatorConsoleService
from aide.app.events import EventBus
from aide.app.sessions import LocalSessionService
from aide.app.text2sql import Text2SqlService
from aide.auth.session import CSRF_HEADER
from aide.persistence.models import (
    ArtifactModel,
    AuditEventModel,
    GatewayDispatchIntentModel,
    OperatorConsoleRunModel,
    WorkflowModel,
)

_PASSWORD = "operator-" + "test-password"
_SECRET = b"0123456789abcdef0123456789abcdef"
_QUESTION = "Total order amount per customer"


class _Slice:
    def __init__(self) -> None:
        self.events = EventBus()

    async def run_offline(self, requirement_text: str, **kwargs: object) -> object:
        raise AssertionError(requirement_text)


class _NoDemo:
    def try_begin(self) -> bool:
        raise AssertionError("the question box must not start a run")


def _app(factory: async_sessionmaker[AsyncSession], *, configured: bool = True) -> FastAPI:
    sessions = LocalSessionService(factory, csrf_secret=_SECRET)
    console = OperatorConsoleService(
        factory,
        sessions=sessions,
        demo=_NoDemo(),  # type: ignore[arg-type]
        operator_password=_PASSWORD,
    )
    return create_app(
        _Slice(),
        sessions=sessions,
        console=console,
        text2sql=Text2SqlService() if configured else None,
    )


def _hidden(html: str, name: str) -> str:
    match = re.search(rf'name="{name}" value="([^"]*)"', html)
    assert match is not None
    return match.group(1)


async def _sign_in(client: AsyncClient) -> str:
    page = await client.get("/console/login")
    response = await client.post(
        "/console/login",
        data={"login_token": _hidden(page.text, "login_token"), "password": _PASSWORD},
    )
    assert response.status_code == 303
    ask = await client.get("/console/ask")
    assert ask.status_code == 200
    return _hidden(ask.text, "csrf_token")


async def _counts(factory: async_sessionmaker[AsyncSession]) -> tuple[int, ...]:
    models: tuple[type[object], ...] = (
        WorkflowModel,
        AuditEventModel,
        ArtifactModel,
        GatewayDispatchIntentModel,
        OperatorConsoleRunModel,
    )
    values: list[int] = []
    async with factory() as db:
        for model in models:
            values.append(int(await db.scalar(select(func.count()).select_from(model)) or 0))
    return tuple(values)


@pytest.mark.asyncio
async def test_question_box_requires_an_operator_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transport = ASGITransport(app=_app(session_factory))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        page = await client.get("/console/ask")
        form = await client.post("/console/ask", data={"question": _QUESTION})
        api = await client.post("/v1/text2sql", json={"question": _QUESTION})
    assert page.status_code == 303
    assert page.headers["location"] == "/console/login"
    assert form.status_code == 401
    assert api.status_code == 401


@pytest.mark.asyncio
async def test_console_page_shows_sql_validation_and_honest_label(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    before = await _counts(session_factory)
    transport = ASGITransport(app=_app(session_factory))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        csrf = await _sign_in(client)
        empty = await client.get("/console/ask")
        home = await client.get("/console")
        answered = await client.post(
            "/console/ask", data={"csrf_token": csrf, "question": _QUESTION}
        )
        forged = await client.post("/console/ask", data={"csrf_token": "x", "question": "q"})

    assert 'name="question"' in empty.text
    assert "No live LLM is configured" in empty.text
    assert 'href="/console/ask"' in home.text

    assert answered.status_code == 200
    html = answered.text
    assert _QUESTION in html
    assert "SELECT c.CUSTOMER_ID" in html
    assert 'data-accepted="true"' in html
    assert 'data-read-only="true"' in html
    assert 'data-in-scope="true"' in html
    assert 'data-explain="valid"' in html
    assert "No live LLM is configured" in html
    assert "recorded replay" in html
    assert "synthetic warehouse fake" in html
    assert answered.headers["Content-Security-Policy"].startswith("default-src 'self'")

    assert forged.status_code == 403
    assert await _counts(session_factory) == before


@pytest.mark.asyncio
async def test_console_escapes_the_question(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transport = ASGITransport(app=_app(session_factory))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        csrf = await _sign_in(client)
        answered = await client.post(
            "/console/ask",
            data={"csrf_token": csrf, "question": "<script>alert(1)</script> revenue?"},
        )
    assert answered.status_code == 200
    assert "<script>alert(1)</script>" not in answered.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt; revenue?" in answered.text


@pytest.mark.asyncio
async def test_console_rejects_empty_and_oversized_questions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transport = ASGITransport(app=_app(session_factory))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        csrf = await _sign_in(client)
        empty = await client.post("/console/ask", data={"csrf_token": csrf, "question": "  "})
        huge = await client.post("/console/ask", data={"csrf_token": csrf, "question": "x" * 501})
    for response in (empty, huge):
        assert response.status_code == 400
        assert 'data-accepted="true"' not in response.text


@pytest.mark.asyncio
async def test_json_api_returns_sql_and_validation(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    before = await _counts(session_factory)
    transport = ASGITransport(app=_app(session_factory))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        csrf = await _sign_in(client)
        ok = await client.post(
            "/v1/text2sql", json={"question": _QUESTION}, headers={CSRF_HEADER: csrf}
        )
        no_csrf = await client.post("/v1/text2sql", json={"question": _QUESTION})
        client_sql = await client.post(
            "/v1/text2sql",
            json={"question": _QUESTION, "sql": "DELETE FROM RAW.SALES.ORDERS"},
            headers={CSRF_HEADER: csrf},
        )
        empty = await client.post(
            "/v1/text2sql", json={"question": "   "}, headers={CSRF_HEADER: csrf}
        )

    assert ok.status_code == 200
    body = ok.json()
    assert body["question"] == _QUESTION
    assert body["sql"].startswith("SELECT")
    assert body["accepted"] is True
    assert body["classification"]["is_read_only"] is True
    assert body["scope"]["in_scope"] is True
    assert body["explain"] == {
        "ran": True,
        "valid": True,
        "error_code": None,
        "error_message": None,
        "target_label": body["explain"]["target_label"],
    }
    assert body["llm_mode"] == "recorded_replay"
    assert "No live LLM is configured" in body["llm_label"]

    assert no_csrf.status_code == 403
    # The box takes a question only. Client SQL is not accepted.
    assert client_sql.status_code == 422
    assert empty.status_code == 400
    assert await _counts(session_factory) == before


@pytest.mark.asyncio
async def test_unconfigured_question_box_says_so(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    transport = ASGITransport(app=_app(session_factory, configured=False))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        page = await client.get("/console/login")
        await client.post(
            "/console/login",
            data={"login_token": _hidden(page.text, "login_token"), "password": _PASSWORD},
        )
        home = await client.get("/console")
        ask = await client.get("/console/ask")
        api = await client.post(
            "/v1/text2sql",
            json={"question": _QUESTION},
            headers={CSRF_HEADER: _hidden(home.text, "csrf_token")},
        )
    assert ask.status_code == 503
    assert "not configured" in ask.text
    assert api.status_code == 503
