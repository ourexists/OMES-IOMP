"""Overlay AI settings from t_system_config key ai. Database fields are ignored."""

import json
import logging
import time

from sqlalchemy import create_engine, text

log = logging.getLogger(__name__)

_DB_KEYS = {
    "dbHost",
    "db_host",
    "dbSchema",
    "db_schema",
    "aiDbName",
    "ai_db_name",
    "dbUsername",
    "db_username",
    "dbPassword",
    "db_password",
    "aiDatabaseUrl",
    "ai_database_url",
}

# name, kind, optional min, max
_SPEC = {
    "ollamaBaseUrl": ("base_url", "str"),
    "ollamaChatModel": ("chat_model", "str"),
    "ollamaEmbedModel": ("embed_model", "str"),
    "portalBaseUrl": ("portal_base_url", "str"),
    "topK": ("top_k", "int", 1, 50),
    "scoreMin": ("score_min", "float", 0, 1),
    "memoryWindow": ("memory_window", "int", 1, 50),
    "factHalfLifeDays": ("fact_half_life_days", "float", 0.1, 3650),
    "maxMessageLength": ("max_message_length", "int", 100, 20000),
    "maxHistory": ("max_history", "int", 1, 100),
}

_engines: dict[str, object] = {}
_fail_until: dict[str, float] = {}


def merge_ai_config(settings, payload: dict | None) -> tuple[bool, bool]:
    """Apply one stored row. Returns whether the embed or chat model identity changed."""
    if not isinstance(payload, dict) or not hasattr(settings, "base_url"):
        return False, False
    embed_before = (settings.base_url, settings.embed_model)
    chat_before = (settings.base_url, settings.chat_model, settings.api_key)
    for key, value in payload.items():
        if key in _DB_KEYS or key not in _SPEC:
            continue
        parsed = _parse(_SPEC[key], value)
        if parsed is None:
            continue
        setattr(settings, _SPEC[key][0], parsed)
    embed_after = (settings.base_url, settings.embed_model)
    chat_after = (settings.base_url, settings.chat_model, settings.api_key)
    return embed_before != embed_after, chat_before != chat_after


def apply_runtime(settings, orchestrator=None, knowledge=None, facts=None) -> dict:
    if not hasattr(settings, "base_url"):
        return {}
    embed_changed, chat_changed = merge_ai_config(settings, load_payload(settings))
    if knowledge is None and orchestrator is not None:
        knowledge = getattr(orchestrator, "knowledge", None)
    if knowledge is not None and embed_changed:
        knowledge._embedder = None
        knowledge._store = None
    if facts is not None:
        facts.half_life_days = settings.fact_half_life_days
    portal = getattr(orchestrator, "portal", None) if orchestrator is not None else None
    if portal is not None:
        portal.base_url = (settings.portal_base_url or "").rstrip("/")
    if chat_changed and orchestrator is not None and hasattr(orchestrator, "bind"):
        from app.main import build_chat_model

        model = build_chat_model(settings)
        orchestrator.bind(model)
        if knowledge is not None:
            knowledge.chat_model = model
    return snapshot(settings)


def snapshot(settings) -> dict:
    return {
        "ollamaBaseUrl": settings.base_url,
        "ollamaChatModel": settings.chat_model,
        "ollamaEmbedModel": settings.embed_model,
        "portalBaseUrl": settings.portal_base_url,
        "topK": settings.top_k,
        "scoreMin": settings.score_min,
        "memoryWindow": settings.memory_window,
        "factHalfLifeDays": settings.fact_half_life_days,
        "maxMessageLength": settings.max_message_length,
        "maxHistory": settings.max_history,
    }


def load_payload(settings) -> dict:
    uri = getattr(settings, "postgres_uri", "")
    if not str(uri).startswith("postgresql"):
        return {}
    now = time.monotonic()
    if _fail_until.get(uri, 0) > now:
        return {}
    try:
        with _engine(uri).connect() as conn:
            row = conn.execute(
                text("SELECT config FROM t_system_config WHERE config_key = :key"),
                {"key": "ai"},
            ).first()
    except Exception:
        log.info("AI config row unavailable")
        _fail_until[uri] = now + 30
        return {}
    if row is None or row[0] is None:
        return {}
    raw = row[0]
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _engine(uri: str):
    engine = _engines.get(uri)
    if engine is None:
        url = "postgresql+psycopg://" + uri[len("postgresql://"):]
        engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 1})
        _engines[uri] = engine
    return engine


def _parse(spec, value):
    kind = spec[1]
    if kind == "str":
        if value is None:
            return None
        text_value = str(value).strip()
        return text_value or None
    if value is None or value == "":
        return None
    try:
        number = int(value) if kind == "int" else float(value)
    except (TypeError, ValueError):
        return None
    if number < spec[2] or number > spec[3]:
        return None
    return number
