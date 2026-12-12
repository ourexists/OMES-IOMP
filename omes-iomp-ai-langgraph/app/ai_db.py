"""Create the AI database only. Never create or alter the business database."""

import logging
import re
from urllib.parse import urlparse

from sqlalchemy import create_engine, text

from app.errors import BusinessError

log = logging.getLogger(__name__)

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def require_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not _NAME.fullmatch(cleaned):
        raise BusinessError("数据库名不合法")
    return cleaned


def database_name(uri: str) -> str:
    return urlparse(uri).path.lstrip("/").split("/")[0]


def assert_not_business(uri: str, business: str) -> None:
    if not str(uri).startswith("postgresql"):
        return
    if database_name(uri).lower() == require_name(business).lower():
        raise BusinessError("禁止在业务库建表")


def ensure_ai_database(settings) -> None:
    """Connect to the maintenance database and create the AI database when it is missing."""
    uri = settings.ai_postgres_uri
    if not str(uri).startswith("postgresql"):
        return
    name = require_name(settings.ai_db_name)
    business = require_name(settings.db_schema)
    if name.lower() == business.lower():
        raise BusinessError("AI 库不能与业务库同名")
    if database_name(uri).lower() != name.lower():
        raise BusinessError("AI 连接与库名不一致")
    admin = settings.maintenance_uri.replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(
        admin,
        isolation_level="AUTOCOMMIT",
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        with engine.connect() as conn:
            found = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": name},
            ).first()
            if found:
                return
            conn.execute(text(f'CREATE DATABASE "{name}"'))
            log.info("created AI database %s", name)
    finally:
        engine.dispose()


def connect_ai(settings) -> str:
    uri = settings.ai_postgres_uri
    assert_not_business(uri, settings.db_schema)
    ensure_ai_database(settings)
    return uri


def guard_ai_url(url: str) -> None:
    """DDL entry points call this so a business-database URI never creates tables."""
    if not str(url).startswith("postgresql"):
        return
    from app.config import Settings

    assert_not_business(url, Settings().db_schema)
