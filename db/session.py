"""Engine and session setup. DATABASE_URL picks the database; SQLite in data/ is the default."""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = f"sqlite:///{os.path.join(BASE_DIR, 'data', 'greenlogistics.db')}"


def database_url() -> str:
    url = os.getenv("DATABASE_URL", DEFAULT_URL)
    # Hosts hand out postgres:// or postgresql:// addresses; name the driver this project installs
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    if url.startswith("postgresql+psycopg"):
        # Free databases sleep when idle and drop connections, so check each one first. No prepared statements,
        # because a connection pooler in front of the database can't keep them.
        return create_engine(url, future=True, pool_pre_ping=True, connect_args={"prepare_threshold": None})
    engine = create_engine(url, future=True, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite ignores foreign keys unless asked
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return engine


def make_sessionmaker(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


_changing = threading.Lock()
_PG_LOCK = 720341  # any number, as long as every copy of the app uses the same one


@contextmanager
def changing(make: sessionmaker):
    """A session for changing orders, plans and runs. Only one change runs at a time, and it reads what the one before
    it saved, so two people can't plan the same order twice or overwrite each other's stops. On PostgreSQL a second
    copy of the app waits too, for example while a new version starts."""
    with _changing, make() as session:
        if session.get_bind().dialect.name == "postgresql":
            @event.listens_for(session, "after_begin")
            def _wait_turn(_session, _transaction, connection):
                connection.execute(text("select pg_advisory_xact_lock(:n)"), {"n": _PG_LOCK})
        yield session


def migrate(url: str | None = None) -> None:
    """Bring the database schema up to date with Alembic."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(BASE_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "migrations"))
    cfg.set_main_option("sqlalchemy.url", (url or database_url()).replace("%", "%%"))
    command.upgrade(cfg, "head")
