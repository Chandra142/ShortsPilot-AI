"""SQLAlchemy 2.0 database session factory supporting PostgreSQL (prod) & SQLite (local/tests)."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.config import get_backend_settings


class Base(DeclarativeBase):
    pass


def build_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_backend_settings().database_url
    connect_args = {}
    engine_kwargs = {"pool_pre_ping": True, "future": True}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False, "timeout": 15}
    else:
        # Sized conservatively for Neon serverless Postgres free tier & Render 512 MB RAM
        engine_kwargs.update({"pool_size": 3, "max_overflow": 2, "pool_recycle": 300})
    eng = create_engine(url, connect_args=connect_args, **engine_kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _conn_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.close()
    return eng


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI request-scoped database session dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope(factory: sessionmaker = SessionLocal) -> Iterator[Session]:
    db = factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_schema(target_engine: Engine | None = None) -> None:
    """Create tables (used in local dev/tests; production uses Alembic migrations)."""
    import backend.models  # noqa: F401
    Base.metadata.create_all(bind=target_engine or engine)
