import json
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import RemoveMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

TZ = timezone(timedelta(hours=8))


def now_text() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")


class SessionStore:
    """shortcut: rows stay until delete. Java only expires the Redis cache, the database rows stay too."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS session (
                session_id TEXT PRIMARY KEY,
                title TEXT,
                operator_id TEXT,
                created_at TEXT,
                updated_at TEXT,
                archived INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS analysis_context (
                session_id TEXT PRIMARY KEY,
                filters_json TEXT,
                dataset_id TEXT,
                scope_label TEXT,
                updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS dataset (
                dataset_id TEXT PRIMARY KEY,
                session_id TEXT,
                operator_id TEXT,
                path TEXT,
                row_count INTEGER,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS file_object (
                file_id TEXT PRIMARY KEY,
                session_id TEXT,
                operator_id TEXT,
                name TEXT,
                format TEXT,
                size INTEGER,
                path TEXT,
                created_at TEXT
            );
            """
        )
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(session)")}
        if "archived" not in columns:
            self._conn.execute("ALTER TABLE session ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        self._conn.commit()

    def create_session(self, title: str, operator_id: str) -> str:
        session_id = str(uuid.uuid4())
        self.ensure_session(session_id, title, operator_id)
        return session_id

    def ensure_session(self, session_id: str, title: str, operator_id: str) -> None:
        now = now_text()
        with self._lock:
            row = self._conn.execute("SELECT session_id FROM session WHERE session_id = ?", (session_id,)).fetchone()
            if row:
                return
            try:
                self._conn.execute(
                    "INSERT INTO session (session_id, title, operator_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (session_id, title, operator_id, now, now),
                )
                self._conn.commit()
            except sqlite3.IntegrityError:
                self._conn.rollback()

    def get_session(self, session_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM session WHERE session_id = ?", (session_id,)).fetchone()
        return _session(row) if row else None

    def list_sessions(self, operator_id: str, include_archived: bool = False) -> list[dict]:
        sql = "SELECT * FROM session WHERE operator_id = ?"
        if not include_archived:
            sql += " AND COALESCE(archived, 0) = 0"
        sql += " ORDER BY updated_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, (operator_id,)).fetchall()
        return [_session(row) for row in rows]

    def set_archived(self, session_id: str, archived: bool) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE session SET archived = ?, updated_at = ? WHERE session_id = ?",
                (1 if archived else 0, now_text(), session_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def update_title(self, session_id: str, title: str) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE session SET title = ?, updated_at = ? WHERE session_id = ?",
                (title, now_text(), session_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            paths = [
                row[0]
                for row in self._conn.execute(
                    "SELECT path FROM file_object WHERE session_id = ? UNION ALL SELECT path FROM dataset WHERE session_id = ?",
                    (session_id, session_id),
                )
            ]
            self._conn.execute("DELETE FROM file_object WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM dataset WHERE session_id = ?", (session_id,))
            self._conn.execute("DELETE FROM analysis_context WHERE session_id = ?", (session_id,))
            cursor = self._conn.execute("DELETE FROM session WHERE session_id = ?", (session_id,))
            self._conn.commit()
            removed = cursor.rowcount > 0
        for path in paths:
            _unlink(path)
        return removed

    def analysis_of(self, session_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT filters_json, dataset_id, scope_label FROM analysis_context WHERE session_id = ?",
                (session_id,),
            ).fetchone()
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
            self._conn.execute(
                """
                INSERT INTO analysis_context (session_id, filters_json, dataset_id, scope_label, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    filters_json = excluded.filters_json,
                    dataset_id = excluded.dataset_id,
                    scope_label = excluded.scope_label,
                    updated_at = excluded.updated_at
                """,
                (session_id, payload, dataset_id, scope_label, now),
            )
            self._conn.commit()

    def save_dataset(self, dataset_id: str, session_id: str, operator_id: str, path: str, row_count: int) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO dataset (dataset_id, session_id, operator_id, path, row_count, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (dataset_id, session_id, operator_id, path, row_count, now_text()),
            )
            self._conn.commit()

    def save_file(self, file_id: str, session_id: str, operator_id: str, name: str, fmt: str, size: int, path: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO file_object (file_id, session_id, operator_id, name, format, size, path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (file_id, session_id, operator_id, name, fmt, size, path, now_text()),
            )
            self._conn.commit()

    def file_for(self, file_id: str, operator_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM file_object WHERE file_id = ? AND operator_id = ?",
                (file_id, operator_id),
            ).fetchone()
        return dict(row) if row else None

    def touch(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE session SET updated_at = ? WHERE session_id = ?",
                (now_text(), session_id),
            )
            self._conn.commit()


def _unlink(path: str | None) -> None:
    if not path:
        return
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        return


def _session(row: sqlite3.Row) -> dict:
    return {
        "sessionId": row["session_id"],
        "title": row["title"],
        "operatorId": row["operator_id"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "archived": bool(row["archived"]) if "archived" in row.keys() else False,
    }


class _ThreadState(TypedDict):
    messages: Annotated[list, add_messages]


class SessionMemory:
    """One LangGraph thread per chat. The session table keeps the title and the operator."""

    def __init__(self, conninfo: str):
        self._context = PostgresSaver.from_conn_string(conninfo)
        self._saver = self._context.__enter__()
        self._saver.setup()
        graph = StateGraph(_ThreadState)
        graph.add_node("keep", lambda state: {})
        graph.add_edge(START, "keep")
        graph.add_edge("keep", END)
        self._graph = graph.compile(checkpointer=self._saver)

    def close(self) -> None:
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
            if role not in ("user", "assistant-thought", "assistant-final"):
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
