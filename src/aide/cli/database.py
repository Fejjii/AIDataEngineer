"""Control-plane database helpers shared by the CLI commands."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import typer
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import OperationalError

# Resolved from the installed package so the CLI works from any working directory.
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "persistence" / "alembic"
_REPO_ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"

UNREACHABLE_EXIT_CODE = 2


def database_url() -> str:
    return os.environ.get(
        "AIDE_DATABASE_URL",
        os.environ.get(
            "AIDE_TEST_DATABASE_URL", "postgresql+psycopg://ubuntu@127.0.0.1:5432/aide_dev"
        ),
    )


def alembic_config(url: str) -> Config:
    config = Config(str(_REPO_ALEMBIC_INI)) if _REPO_ALEMBIC_INI.is_file() else Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser interpolation: escape percent-encoded URL characters.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def migrate(url: str) -> None:
    command.upgrade(alembic_config(url), "head")


@contextmanager
def database_errors() -> Iterator[None]:
    """Turn an unreachable control-plane database into one line and exit code 2.

    The message never includes the URL, so credentials cannot leak.
    """
    try:
        yield
    except OperationalError as exc:
        cause = type(exc.orig or exc).__name__
        typer.echo(
            f"error: cannot reach the control-plane database ({cause}); check AIDE_DATABASE_URL",
            err=True,
        )
        raise typer.Exit(UNREACHABLE_EXIT_CODE) from None


__all__ = ["alembic_config", "database_errors", "database_url", "migrate"]
