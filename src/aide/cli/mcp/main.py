"""Run the read-only MCP server: ``python -m aide.cli.mcp [--http] [--port N]``.

Composition root for the MCP server. Reads ``AIDE_DATABASE_URL`` for run
history. Without it the SQL tools still work and the run tools report that
history is unavailable. Every database connection is opened with
``default_transaction_read_only=on``.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from aide.app.console.runs import ReadOnlyRunReader
from aide.app.text2sql import Text2SqlService
from aide.cli.mcp import McpServer, create_mcp_http_app, serve_stdio
from aide.cli.mcp.transports import is_loopback
from aide.persistence.database import create_session_factory

DEFAULT_HTTP_PORT = 8765


def read_only_session_factory(database_url: str) -> async_sessionmaker[AsyncSession]:
    """Every connection starts read-only, so a write fails inside PostgreSQL."""
    engine = create_async_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"options": "-c default_transaction_read_only=on"},
    )
    return create_session_factory(engine)


def build_server(database_url: str | None) -> McpServer:
    runs = ReadOnlyRunReader(read_only_session_factory(database_url)) if database_url else None
    return McpServer(runs=runs, sql=Text2SqlService())


def ensure_loopback(host: str) -> None:
    if not is_loopback(host):
        raise SystemExit(f"refusing to bind the MCP HTTP transport to non-loopback host {host!r}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m aide.cli.mcp", description=__doc__)
    parser.add_argument("--http", action="store_true", help="serve Streamable HTTP on /mcp")
    parser.add_argument("--host", default="127.0.0.1", help="loopback host for --http")
    parser.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT, help="port for --http")
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    server = build_server(os.environ.get("AIDE_DATABASE_URL"))
    if args.http:
        ensure_loopback(args.host)
        import uvicorn

        app = create_mcp_http_app(server)
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
        return
    asyncio.run(serve_stdio(server, sys.stdin, sys.stdout))


if __name__ == "__main__":
    main()
