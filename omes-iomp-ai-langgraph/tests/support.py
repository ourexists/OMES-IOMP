from contextlib import contextmanager

from app.config import Settings
from app.context import pop, push


def isolated_settings(tmp_path, **overrides) -> Settings:
    """SQLite file for AI tables. The business URI still names omes and is not opened."""
    url = "sqlite:///" + (tmp_path / "ai.sqlite").as_posix()
    values = {
        "internal_key": "",
        "vector_provider": "memory",
        "base_url": "http://127.0.0.1:9/v1",
        "ai_database_url": url,
        "db_schema": "omes",
        "ai_db_name": "omes_ai",
        "db_host": "127.0.0.1:1",
        "db_username": "postgres",
        "db_password": "postgres",
    }
    values.update(overrides)
    return Settings(**values)


@contextmanager
def actor(operator: str = "u1", tenant: str = "t1"):
    tokens = push({}, operator, tenant)
    try:
        yield
    finally:
        pop(tokens)
