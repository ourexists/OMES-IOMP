"""Distilled facts for one operator. Exact cosine over that operator's rows."""

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timedelta, timezone

from langchain_core.messages import HumanMessage
from sqlalchemy import text

from app.toolkits.database import app_engine

TZ = timezone(timedelta(hours=8))
_INJECT = 3
# shortcut: 0.25 drops weak matches; raise it when unrelated facts show up in answers
_MIN_COSINE = 0.25
_BODY_LIMIT = 80

_DDL = (
    "CREATE SCHEMA IF NOT EXISTS ai",
    """
    CREATE TABLE IF NOT EXISTS ai.operator_fact (
        fact_id TEXT PRIMARY KEY,
        operator_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        body TEXT NOT NULL,
        body_hash TEXT NOT NULL,
        session_id TEXT,
        confidence DOUBLE PRECISION NOT NULL,
        importance DOUBLE PRECISION NOT NULL,
        pinned BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL,
        last_used_at TIMESTAMPTZ,
        forgotten_at TIMESTAMPTZ,
        embedding DOUBLE PRECISION[] NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS operator_fact_operator
    ON ai.operator_fact (operator_id)
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS operator_fact_live
    ON ai.operator_fact (operator_id, body_hash)
    WHERE forgotten_at IS NULL
    """,
)

_PROMPT = """从这一轮抽出可跨会话使用的事实，最多 3 条。
只保留稳定偏好、职责、设备或车间归属。不要保留查询步骤、当次统计数字、告警条数和文件内容。
没有就输出 []。只输出 JSON 数组，元素为 {{"text":"不超过80字","kind":"fact或preference","importance":0到1的小数}}。

用户：
{user}

回答：
{answer}
"""


_SQLITE = (
    """
    CREATE TABLE IF NOT EXISTS operator_fact (
        fact_id TEXT PRIMARY KEY,
        operator_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        body TEXT NOT NULL,
        body_hash TEXT NOT NULL,
        session_id TEXT,
        confidence REAL NOT NULL,
        importance REAL NOT NULL,
        pinned INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_used_at TEXT,
        forgotten_at TEXT,
        embedding TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS operator_fact_operator ON operator_fact (operator_id)",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS operator_fact_live
    ON operator_fact (operator_id, body_hash)
    WHERE forgotten_at IS NULL
    """,
)


class OperatorFacts:
    def __init__(self, url: str, embed, half_life_days: float = 30):
        from app.ai_db import guard_ai_url

        guard_ai_url(url)
        self._embed = embed
        self.half_life_days = half_life_days
        self._engine = app_engine(url)
        self._postgres = self._engine.dialect.name.startswith("postgres")
        self._table = "ai.operator_fact" if self._postgres else "operator_fact"
        with self._engine.begin() as conn:
            for statement in (_DDL if self._postgres else _SQLITE):
                conn.execute(text(statement))

    def recall(self, operator_id: str, question: str) -> str:
        if not operator_id or not str(question or "").strip():
            return ""
        query = self._vector(question)
        if not query:
            return ""
        # shortcut: loads every live fact for one operator; cap the query when one person holds thousands
        with self._engine.begin() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT fact_id, body, importance, pinned, created_at, embedding
                    FROM {self._table}
                    WHERE operator_id = :operator_id AND forgotten_at IS NULL
                    """
                ),
                {"operator_id": operator_id},
            ).mappings().all()
        now = datetime.now(TZ)
        ranked = []
        for row in rows:
            cosine = _cosine(query, _numbers(row["embedding"]))
            if cosine < _MIN_COSINE:
                continue
            ranked.append((_score(cosine, row, now, self.half_life_days), row["fact_id"], row["body"]))
        ranked.sort(key=lambda item: item[0], reverse=True)
        picked = ranked[:_INJECT]
        if not picked:
            return ""
        self._touch([item[1] for item in picked], now)
        lines = ["长期记忆（供参考，不要原样复述）："]
        lines.extend(f"- {item[2]}" for item in picked)
        return "\n".join(lines)

    def distill(self, model, operator_id: str, session_id: str, user_text: str, answer: str) -> None:
        if not operator_id or model is None:
            return
        prompt = _PROMPT.format(user=_clip(user_text, 1500), answer=_clip(answer, 1500))
        response = model.invoke([HumanMessage(content=prompt)])
        for item in _parsed(getattr(response, "content", ""))[:_INJECT]:
            vector = self._vector(item["text"])
            if not vector:
                continue
            self.add(
                operator_id,
                item["text"],
                vector,
                kind=item["kind"],
                session_id=session_id,
                importance=item["importance"],
            )

    def add(
        self,
        operator_id: str,
        body: str,
        embedding: list[float],
        kind: str = "fact",
        session_id: str | None = None,
        confidence: float = 0.7,
        importance: float = 0.5,
        pinned: bool = False,
        created_at: datetime | None = None,
    ) -> bool:
        text_body = " ".join(str(body or "").split())
        vector = [float(item) for item in embedding or []]
        if not operator_id or not text_body or not vector:
            return False
        if len(text_body) > _BODY_LIMIT:
            text_body = text_body[:_BODY_LIMIT]
        when = created_at or datetime.now(TZ)
        if when.tzinfo is None:
            when = when.replace(tzinfo=TZ)
        body_hash = hashlib.sha256(text_body.encode("utf-8")).hexdigest()
        embedding_sql = "CAST(:embedding AS double precision[])" if self._postgres else ":embedding"
        with self._engine.begin() as conn:
            existing = conn.execute(
                text(
                    f"""
                    SELECT fact_id FROM {self._table}
                    WHERE operator_id = :operator_id AND body_hash = :body_hash AND forgotten_at IS NULL
                    """
                ),
                {"operator_id": operator_id, "body_hash": body_hash},
            ).first()
            if existing:
                return False
            conn.execute(
                text(
                    f"""
                    INSERT INTO {self._table} (
                        fact_id, operator_id, kind, body, body_hash, session_id,
                        confidence, importance, pinned, created_at, embedding
                    ) VALUES (
                        :fact_id, :operator_id, :kind, :body, :body_hash, :session_id,
                        :confidence, :importance, :pinned, :created_at, {embedding_sql}
                    )
                    """
                ),
                {
                    "fact_id": str(uuid.uuid4()),
                    "operator_id": operator_id,
                    "kind": kind if kind in ("fact", "preference") else "fact",
                    "body": text_body,
                    "body_hash": body_hash,
                    "session_id": session_id,
                    "confidence": confidence,
                    "importance": min(1.0, max(0.0, float(importance))),
                    "pinned": bool(pinned),
                    "created_at": when if self._postgres else when.isoformat(),
                    "embedding": _literal(vector),
                },
            )
            return True

    def discard(self, operator_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(f"DELETE FROM {self._table} WHERE operator_id = :operator_id"),
                {"operator_id": operator_id},
            )

    def _vector(self, text_body: str):
        try:
            values = self._embed(text_body)
        except Exception:
            return None
        if not values:
            return None
        return [float(item) for item in values]

    def _touch(self, fact_ids: list[str], now: datetime) -> None:
        stored = now if self._postgres else now.isoformat()
        with self._engine.begin() as conn:
            for fact_id in fact_ids:
                conn.execute(
                    text(f"UPDATE {self._table} SET last_used_at = :now WHERE fact_id = :fact_id"),
                    {"now": stored, "fact_id": fact_id},
                )


def _when(value) -> datetime:
    if isinstance(value, datetime):
        created = value
    else:
        text_value = str(value)
        if text_value.endswith("Z"):
            text_value = text_value[:-1] + "+00:00"
        created = datetime.fromisoformat(text_value)
    if created.tzinfo is None:
        created = created.replace(tzinfo=TZ)
    return created


def _score(cosine: float, row, now: datetime, half_life_days: float) -> float:
    created = _when(row["created_at"])
    age_days = max(0.0, (now - created).total_seconds() / 86400)
    if row["pinned"] or half_life_days <= 0:
        decay = 1.0
    else:
        decay = math.exp(-math.log(2) * age_days / half_life_days)
    return cosine * float(row["importance"]) * decay


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _numbers(value) -> list[float]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.strip().strip("{}")
        if not raw:
            return []
        return [float(part) for part in raw.split(",")]
    return [float(item) for item in value]


def _literal(values: list[float]) -> str:
    return "{" + ",".join(f"{item:.8g}" for item in values) + "}"


def _clip(value: str, limit: int) -> str:
    text_body = str(value or "").strip()
    if len(text_body) <= limit:
        return text_body
    return text_body[:limit] + "…"


def _as_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(content or "")


def _parsed(content) -> list[dict]:
    content = _as_text(content)
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.I)
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start < 0 or end < start:
        return []
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    found = []
    for item in data:
        if not isinstance(item, dict):
            continue
        body = " ".join(str(item.get("text") or "").split())
        if len(body) < 2:
            continue
        kind = str(item.get("kind") or "fact").strip().lower()
        try:
            importance = float(item.get("importance", 0.5))
        except (TypeError, ValueError):
            importance = 0.5
        found.append({
            "text": body[:_BODY_LIMIT],
            "kind": kind if kind in ("fact", "preference") else "fact",
            "importance": min(1.0, max(0.0, importance)),
        })
    return found
