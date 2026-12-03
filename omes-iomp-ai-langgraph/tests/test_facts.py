import uuid
from datetime import datetime, timedelta

import pytest
import sqlglot
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from sqlalchemy import text

from app.agents.graph import to_history
from app.chat.facts import _DDL, _parsed, _score
from app.chat.facts import TZ, OperatorFacts
from app.chat.service import ChatService
from app.config import Settings
from app.context import pop, push


def _embed(text_body: str):
    if "车间" in text_body:
        return [1.0, 0.0]
    if "夜班" in text_body:
        return [0.0, 1.0]
    return [0.2, 0.2]


def _facts():
    settings = Settings(internal_key="", vector_provider="memory", base_url="http://127.0.0.1:9/v1")
    try:
        return OperatorFacts(settings.postgres_uri, _embed, 30)
    except Exception:
        pytest.skip("postgres unavailable")


def test_half_life_pin_and_parse():
    now = datetime.now(TZ)
    old = {"importance": 1, "pinned": False, "created_at": now - timedelta(days=30)}
    pinned = {"importance": 1, "pinned": True, "created_at": now - timedelta(days=30)}
    assert _score(1, old, now, 30) == pytest.approx(0.5)
    assert _score(1, pinned, now, 30) == pytest.approx(1)
    parsed = _parsed('说明\n[{"text":"负责 A 车间","kind":"preference","importance":2}]')
    assert parsed == [{"text": "负责 A 车间", "kind": "preference", "importance": 1.0}]
    assert _parsed("没有") == []
    blocks = [{"type": "text", "text": '[{"text":"夜班","kind":"fact","importance":0.4}]'}]
    assert _parsed(blocks)[0]["text"] == "夜班"
    for statement in _DDL:
        sqlglot.parse_one(statement, read="postgres")


def test_recalled_note_stays_off_the_stored_turn():
    service = ChatService.__new__(ChatService)

    class Stub:
        def recall(self, operator, question):
            return "长期记忆（供参考，不要原样复述）：\n- 负责 A 车间"

        def distill(self, *args, **kwargs):
            raise RuntimeError("down")

    service.facts = Stub()
    service.orchestrator = type("Orchestrator", (), {"model": object()})()
    turn = {"sessionId": "s", "message": "A车间有几台在线", "typed": "A车间有几台在线"}
    history = [HumanMessage(content=turn["message"])]
    tokens = push({}, "fact-user")
    try:
        service._insert_facts(history, turn)
        service._remember(turn, "在线 3 台")
    finally:
        pop(tokens)
    assert turn["message"] == "A车间有几台在线"
    assert isinstance(history[0], SystemMessage)
    assert history[0].content.startswith("长期记忆")
    assert history[-1].content == turn["message"]
    assert turn["memory"] == history[0].content
    restored = to_history([
        {"role": "user", "content": "上一问"},
        {"role": "assistant-final", "content": "上一答"},
        {"role": "memory", "content": history[0].content},
    ])
    assert restored[0].content == history[0].content
    assert restored[1].content == "上一问"


def test_recall_and_distill_use_typed_words_not_the_attachment():
    service = ChatService.__new__(ChatService)
    seen = []

    class Facts:
        def recall(self, operator, question):
            seen.append(("recall", question))
            return ""

        def distill(self, model, operator_id, session_id, user_text, answer):
            seen.append(("distill", user_text))

    service.facts = Facts()
    service.orchestrator = type("Orchestrator", (), {"model": object()})()
    service.settings = type("Settings", (), {"max_message_length": 4000})()
    service.sessions = type("Sessions", (), {
        "get_session": staticmethod(lambda session_id: {"operatorId": "fact-user", "title": "已有标题"}),
    })()
    file_text = "[文件 台账.txt]\n附件正文：二号线设备清单"
    tokens = push({}, "fact-user")
    try:
        turn = service.prepare({
            "sessionId": "s",
            "message": "A车间有几台在线",
            "fileText": file_text,
        })
        service._insert_facts([], turn)
        service._remember(turn, "在线 3 台")
        attached = service.prepare({"sessionId": "s", "fileText": file_text})
        kept = SystemMessage(
            content="长期记忆（供参考）：\n- 负责 A 车间",
            additional_kwargs={"role": "memory"},
        )
        history = [kept, HumanMessage(content=attached["message"])]
        service._insert_facts(history, attached)
        service._remember(attached, "收到")
    finally:
        pop(tokens)
    assert turn["typed"] == "A车间有几台在线"
    assert turn["message"] == f"A车间有几台在线\n\n{file_text}"
    assert attached["typed"] == ""
    assert attached["message"] == file_text
    assert seen == [("recall", "A车间有几台在线"), ("distill", "A车间有几台在线")]
    assert history[0] is kept
    assert len(history) == 2


def _count(facts: OperatorFacts, operator_id: str) -> int:
    with facts._engine.begin() as conn:
        return conn.execute(
            text("SELECT count(*) FROM ai.operator_fact WHERE operator_id = :operator_id"),
            {"operator_id": operator_id},
        ).scalar()


def test_recall_ranks_cosine_then_pin_and_age():
    facts = _facts()
    operator = "fact-" + uuid.uuid4().hex
    other = operator + "-other"
    old = datetime.now(TZ) - timedelta(days=60)
    try:
        assert facts.add(operator, "负责 A 车间", [1.0, 0.0], importance=0.9)
        assert not facts.add(operator, "负责 A 车间", [1.0, 0.0], importance=0.9)
        facts.add(operator, "偏好夜班", [0.0, 1.0], importance=1)
        facts.add(other, "负责 B 车间", [1.0, 0.0], importance=1)
        note = facts.recall(operator, "A车间的设备")
        assert "负责 A 车间" in note
        assert "夜班" not in note
        assert "B 车间" not in note
        assert _count(facts, operator) == 2

        fresh = operator + "-age"
        facts.add(fresh, "负责 A 车间旧", [1.0, 0.0], importance=1, created_at=old)
        facts.add(fresh, "负责 A 车间新", [1.0, 0.0], importance=1)
        aged = facts.recall(fresh, "车间")
        assert aged.index("新") < aged.index("旧")

        pinned = operator + "-pin"
        facts.add(pinned, "负责 A 车间旧", [1.0, 0.0], importance=1, created_at=old)
        facts.add(pinned, "负责 A 车间钉住", [1.0, 0.0], importance=1, created_at=old, pinned=True)
        held = facts.recall(pinned, "车间")
        assert held.index("钉住") < held.index("旧")
    finally:
        for item in (operator, other, operator + "-age", operator + "-pin"):
            facts.discard(item)


def test_distill_keeps_one_fact():
    facts = _facts()
    operator = "fact-" + uuid.uuid4().hex

    class Model:
        def invoke(self, messages):
            return AIMessage(content='说明\n[{"text":"负责 A 车间","kind":"preference","importance":2}]')

    try:
        facts.distill(Model(), operator, "s1", "我负责 A 车间", "好的")
        facts.distill(Model(), operator, "s1", "我负责 A 车间", "好的")
        assert _count(facts, operator) == 1
        with facts._engine.begin() as conn:
            row = conn.execute(
                text("SELECT kind, importance FROM ai.operator_fact WHERE operator_id = :operator_id"),
                {"operator_id": operator},
            ).mappings().one()
        assert row["kind"] == "preference"
        assert row["importance"] == 1
        assert "负责 A 车间" in facts.recall(operator, "车间设备")
        facts.distill(type("Empty", (), {"invoke": lambda self, messages: AIMessage(content="没有")})(), operator, "s1", "今天天气", "好")
        assert _count(facts, operator) == 1
    finally:
        facts.discard(operator)


