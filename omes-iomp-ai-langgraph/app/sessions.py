import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, TypedDict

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
                updated_at TEXT
            );
            CREATE TABLE IF NOT EXISTS audit (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                operator_id TEXT,
                action TEXT,
                success INTEGER,
                message TEXT,
                created_at TEXT
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_session(self, title: str, operator_id: str) -> str:
        session_id = str(uuid.uuid4())
        now = now_text()
        with self._lock:
            self._conn.execute(
                "INSERT INTO session (session_id, title, operator_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (session_id, title, operator_id, now, now),
            )
            self._conn.commit()
        return session_id

    def get_session(self, session_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM session WHERE session_id = ?", (session_id,)).fetchone()
        return _session(row) if row else None

    def list_sessions(self, operator_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM session WHERE operator_id = ? ORDER BY updated_at DESC",
                (operator_id,),
            ).fetchall()
        return [_session(row) for row in rows]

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
            cursor = self._conn.execute("DELETE FROM session WHERE session_id = ?", (session_id,))
            self._conn.commit()
            return cursor.rowcount > 0

    def touch(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE session SET updated_at = ? WHERE session_id = ?",
                (now_text(), session_id),
            )
            self._conn.commit()

    def save_audit(self, session_id: str, operator_id: str, action: str, success: bool, message: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit (id, session_id, operator_id, action, success, message, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), session_id, operator_id, action, 1 if success else 0, message, now_text()),
            )
            self._conn.commit()


def _session(row: sqlite3.Row) -> dict:
    return {
        "sessionId": row["session_id"],
        "title": row["title"],
        "operatorId": row["operator_id"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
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
