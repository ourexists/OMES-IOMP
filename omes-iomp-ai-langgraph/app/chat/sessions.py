import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import RemoveMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy import text

from app.config import ROOT
from app.toolkits.database import app_engine

TZ = timezone(timedelta(hours=8))

_SESSION_DDL = (
    """
    CREATE TABLE IF NOT EXISTS session (
        session_id TEXT PRIMARY KEY,
        title TEXT,
        operator_id TEXT,
        created_at TEXT,
        updated_at TEXT,
        archived INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS analysis_context (
        session_id TEXT PRIMARY KEY,
        filters_json TEXT,
        dataset_id TEXT,
        scope_label TEXT,
        updated_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS dataset (
        dataset_id TEXT PRIMARY KEY,
        session_id TEXT,
        operator_id TEXT,
        path TEXT,
        row_count INTEGER,
        created_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS file_object (
        file_id TEXT PRIMARY KEY,
        session_id TEXT,
        operator_id TEXT,
        name TEXT,
        format TEXT,
        size INTEGER,
        path TEXT,
        created_at TEXT
    )
    """,
)


def now_text() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


class SessionStore:
    """shortcut: rows stay until delete. Java only expires the Redis cache, the database rows stay too."""

    def __init__(self, url: str):
        from app.ai_db import guard_ai_url

        guard_ai_url(url)
        self.path = ROOT / "data"
        self.path.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._engine = app_engine(url)
        with self._engine.begin() as conn:
            for statement in _SESSION_DDL:
                conn.execute(text(statement))

    def create_session(self, title: str, operator_id: str) -> str:
        session_id = str(uuid.uuid4())
        self.ensure_session(session_id, title, operator_id)
        return session_id

    def ensure_session(self, session_id: str, title: str, operator_id: str) -> None:
        now = now_text()
        with self._lock:
            with self._engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        INSERT INTO session (session_id, title, operator_id, created_at, updated_at)
                        VALUES (:session_id, :title, :operator_id, :created_at, :updated_at)
                        ON CONFLICT(session_id) DO NOTHING
                        """
                    ),
                    {
                        "session_id": session_id,
                        "title": title,
                        "operator_id": operator_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )

    def get_session(self, session_id: str) -> dict | None:
        with self._lock:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text("SELECT * FROM session WHERE session_id = :session_id"),
                    {"session_id": session_id},
                ).mappings().first()
        return _session(row) if row else None

    def list_sessions(self, operator_id: str, include_archived: bool = False) -> list[dict]:
        sql = "SELECT * FROM session WHERE operator_id = :operator_id"
        if not include_archived:
            sql += " AND COALESCE(archived, 0) = 0"
        sql += " ORDER BY updated_at DESC"
        with self._lock:
            with self._engine.connect() as conn:
                rows = conn.execute(text(sql), {"operator_id": operator_id}).mappings().all()
        return [_session(row) for row in rows]

    def set_archived(self, session_id: str, archived: bool) -> bool:
        with self._lock:
            with self._engine.begin() as conn:
                cursor = conn.execute(
                    text("UPDATE session SET archived = :archived, updated_at = :updated_at WHERE session_id = :session_id"),
                    {"archived": 1 if archived else 0, "updated_at": now_text(), "session_id": session_id},
                )
                return cursor.rowcount > 0

    def update_title(self, session_id: str, title: str) -> bool:
        with self._lock:
            with self._engine.begin() as conn:
                cursor = conn.execute(
                    text("UPDATE session SET title = :title, updated_at = :updated_at WHERE session_id = :session_id"),
                    {"title": title, "updated_at": now_text(), "session_id": session_id},
                )
                return cursor.rowcount > 0

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            with self._engine.begin() as conn:
                paths = [
                    row[0]
                    for row in conn.execute(
                        text(
                            """
                            SELECT path FROM file_object WHERE session_id = :session_id
                            UNION ALL
                            SELECT path FROM dataset WHERE session_id = :session_id
                            """
                        ),
                        {"session_id": session_id},
                    )
                ]
                conn.execute(text("DELETE FROM file_object WHERE session_id = :session_id"), {"session_id": session_id})
                conn.execute(text("DELETE FROM dataset WHERE session_id = :session_id"), {"session_id": session_id})
                conn.execute(text("DELETE FROM analysis_context WHERE session_id = :session_id"), {"session_id": session_id})
                cursor = conn.execute(text("DELETE FROM session WHERE session_id = :session_id"), {"session_id": session_id})
                removed = cursor.rowcount > 0
        for path in paths:
            _unlink(path)
        return removed

    def analysis_of(self, session_id: str) -> dict | None:
        with self._lock:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text("SELECT filters_json, dataset_id, scope_label FROM analysis_context WHERE session_id = :session_id"),
                    {"session_id": session_id},
                ).mappings().first()
        if row is None:
            return None
        try:
            filters = json.loads(row["filters_json"] or "{}")
        except json.JSONDecodeError:
            filters = {}
        if not isinstance(filters, dict):
            filters = {}
        filters["dataset_id"] = row["dataset_id"]
        filters["scope_label"] = row["scope_label"]
        return filters

    def save_analysis(self, session_id: str, filters: dict, dataset_id: str, scope_label: str) -> None:
        now = now_text()
        payload = json.dumps(filters, ensure_ascii=False)
        with self._lock:
            with self._engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        INSERT INTO analysis_context (session_id, filters_json, dataset_id, scope_label, updated_at)
                        VALUES (:session_id, :filters_json, :dataset_id, :scope_label, :updated_at)
                        ON CONFLICT(session_id) DO UPDATE SET
                            filters_json = excluded.filters_json,
                            dataset_id = excluded.dataset_id,
                            scope_label = excluded.scope_label,
                            updated_at = excluded.updated_at
                        """
                    ),
                    {
                        "session_id": session_id,
                        "filters_json": payload,
                        "dataset_id": dataset_id,
                        "scope_label": scope_label,
                        "updated_at": now,
                    },
                )

    def save_dataset(self, dataset_id: str, session_id: str, operator_id: str, path: str, row_count: int) -> None:
        with self._lock:
            with self._engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        INSERT INTO dataset (dataset_id, session_id, operator_id, path, row_count, created_at)
                        VALUES (:dataset_id, :session_id, :operator_id, :path, :row_count, :created_at)
                        """
                    ),
                    {
                        "dataset_id": dataset_id,
                        "session_id": session_id,
                        "operator_id": operator_id,
                        "path": path,
                        "row_count": row_count,
                        "created_at": now_text(),
                    },
                )

    def save_file(self, file_id: str, session_id: str, operator_id: str, name: str, fmt: str, size: int, path: str) -> None:
        with self._lock:
            with self._engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        INSERT INTO file_object (file_id, session_id, operator_id, name, format, size, path, created_at)
                        VALUES (:file_id, :session_id, :operator_id, :name, :format, :size, :path, :created_at)
                        """
                    ),
                    {
                        "file_id": file_id,
                        "session_id": session_id,
                        "operator_id": operator_id,
                        "name": name,
                        "format": fmt,
                        "size": size,
                        "path": path,
                        "created_at": now_text(),
                    },
                )

    def file_for(self, file_id: str, operator_id: str) -> dict | None:
        with self._lock:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text("SELECT * FROM file_object WHERE file_id = :file_id AND operator_id = :operator_id"),
                    {"file_id": file_id, "operator_id": operator_id},
                ).mappings().first()
        return dict(row) if row else None

    def touch(self, session_id: str) -> None:
        with self._lock:
            with self._engine.begin() as conn:
                conn.execute(
                    text("UPDATE session SET updated_at = :updated_at WHERE session_id = :session_id"),
                    {"updated_at": now_text(), "session_id": session_id},
                )


def _unlink(path: str | None) -> None:
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        return


def _session(row) -> dict:
    return {
        "sessionId": row["session_id"],
        "title": row["title"],
        "operatorId": row["operator_id"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "archived": bool(row["archived"]),
    }


class _ThreadState(TypedDict):
    messages: Annotated[list, add_messages]


class SessionMemory:
    """One LangGraph thread per chat. The session table keeps the title and the operator."""

    def __init__(self, conninfo: str):
        from app.ai_db import guard_ai_url

        guard_ai_url(conninfo)
        self._context = None
        if str(conninfo).startswith("postgresql"):
            self._context = PostgresSaver.from_conn_string(conninfo)
            self._saver = self._context.__enter__()
            self._saver.setup()
        else:
            from langgraph.checkpoint.memory import MemorySaver

            self._saver = MemorySaver()
        graph = StateGraph(_ThreadState)
        graph.add_node("keep", lambda state: {})
        graph.add_edge(START, "keep")
        graph.add_edge("keep", END)
        self._graph = graph.compile(checkpointer=self._saver)

    def close(self) -> None:
        if self._context is not None:
            self._context.__exit__(None, None, None)

    def messages(self, session_id: str) -> list:
        snapshot = self._graph.get_state(_config(session_id))
        return list((snapshot.values or {}).get("messages") or [])

    def append(self, session_id: str, messages: list) -> None:
        if not messages:
            return
        self._graph.update_state(_config(session_id), {"messages": messages}, as_node="keep")

    def replace_after_last_user(self, session_id: str, messages: list) -> None:
        """Drop the previous answer and thought, then store the new ones. Same user turn stays."""
        existing = self.messages(session_id)
        last_user = -1
        for index, message in enumerate(existing):
            extra = getattr(message, "additional_kwargs", None) or {}
            if extra.get("role") == "user" or getattr(message, "type", "") == "human":
                last_user = index
        removals = []
        if last_user >= 0:
            for message in existing[last_user + 1:]:
                message_id = getattr(message, "id", None)
                if message_id:
                    removals.append(RemoveMessage(id=message_id))
        self.append(session_id, [*removals, *messages])

    def delete(self, session_id: str) -> None:
        self._saver.delete_thread(session_id)

    def views(self, session_id: str) -> list[dict]:
        rows = []
        for message in self.messages(session_id):
            extra = getattr(message, "additional_kwargs", None) or {}
            content = message.content if isinstance(message.content, str) else str(message.content or "")
            role = extra.get("role")
            if role not in ("user", "assistant-thought", "assistant-final", "memory"):
                role = "user" if getattr(message, "type", "") == "human" else "assistant-final"
            rows.append({
                "id": message.id or "",
                "sessionId": session_id,
                "role": role,
                "content": content,
                "createdAt": extra.get("createdAt") or "",
            })
        return rows


def _config(session_id: str) -> dict:
    return {"configurable": {"thread_id": session_id}}
