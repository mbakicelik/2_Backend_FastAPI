"""MSSQL veritabanı bağlantısı ve SQLAlchemy 2.0 oturum yönetimi (yalnızca MSSQL)."""
from __future__ import annotations

import logging
from typing import Any, Generator, Optional

from app.core.config import get_settings, validate_mssql_url

logger = logging.getLogger("smart_warehouse_backend.db")

try:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

    SQLALCHEMY_AVAILABLE = True
except ImportError:
    SQLALCHEMY_AVAILABLE = False
    Session = Any  # type: ignore


class Base(DeclarativeBase if SQLALCHEMY_AVAILABLE else object):  # type: ignore
    pass


def create_db_engine(database_url: Optional[str] = None):
    if not SQLALCHEMY_AVAILABLE:
        raise RuntimeError("SQLAlchemy kurulu değil.")
    url = validate_mssql_url(database_url or get_settings().database_url)
    return create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_recycle=1800,
    )


engine = create_db_engine() if SQLALCHEMY_AVAILABLE else None
SessionLocal = (
    sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    if SQLALCHEMY_AVAILABLE
    else None
)


def get_db_dialect() -> Optional[str]:
    if engine is None:
        return None
    return str(engine.dialect.name)


def get_db() -> Generator[Any, None, None]:
    if SessionLocal is None:
        raise RuntimeError("SQLAlchemy kurulu değil.")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_connection() -> bool:
    """GET /health için gerçek MSSQL veritabanı bağlantı testi (P2-9)."""
    if engine is None:
        return False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.error("MSSQL veritabanı sağlık kontrolü başarısız: %s", exc)
        return False
