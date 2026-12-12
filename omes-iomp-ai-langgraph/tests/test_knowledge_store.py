from urllib.parse import urlparse

from langchain_core.embeddings import Embeddings
from sqlalchemy import text

from app.ai_db import ensure_ai_database
from app.config import Settings
from app.errors import BusinessError
from app.knowledge import KnowledgeBase
from app.knowledge.store import ABSTAIN_TEXT, _unstructured
from app.chat.sessions import SessionStore
from tests.support import actor


class AxisEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        if "断电" in text:
            return [1.0, 0.0]
        return [0.0, 1.0]


def _base(ai_settings, provider: str = "memory") -> KnowledgeBase:
    base = KnowledgeBase(ai_settings(vector_provider=provider))
    base._embedder = AxisEmbeddings()
    return base


def test_memory_store_returns_the_closer_chunk(ai_settings):
    base = _base(ai_settings, "memory")
    with actor():
        view = base.add_document("手册", "guide", "manual", ["先断电", "再加油"])
        hits = base.search_hits("怎么断电", 1)
        assert hits[0]["text"] == "先断电"
        assert hits[0]["title"] == "手册"
        assert hits[0]["chunkId"]
        assert hits[0]["paraNo"] == 1
        assert hits[0]["score"] > 0.9
        assert base.delete_document(view["id"])
        assert base.search_hits("怎么断电", 5) == []


def test_catalog_keeps_manual_and_inspection_cases(ai_settings):
    settings = ai_settings()
    base = KnowledgeBase(settings)
    base._embedder = AxisEmbeddings()
    with actor():
        base.add_document("手册", "guide", "manual", ["先断电"])
        base.add_document("旧巡检", "inspection", "inspection", ["旧振动"], "inspection:old")
        restored = KnowledgeBase(settings)
        restored._embedder = AxisEmbeddings()
        titles = [item["title"] for item in restored.list_documents()]
        assert "手册" in titles
        assert "旧巡检" in titles
        kept = next(item for item in restored.list_documents() if item["title"] == "手册")
        assert kept["status"] == "published"
        assert kept["version"] == 1
        assert kept["visibility"] == "tenant"
        assert restored.delete_document(kept["id"])
        assert restored.search_hits("怎么断电", 5) == []
        again = KnowledgeBase(settings)
        titles = [item["title"] for item in again.list_documents()]
        assert "手册" not in titles
        assert "旧巡检" in titles


def test_postgres_store_returns_the_closer_chunk(ai_settings):
    base = _base(ai_settings, "postgres")
    with actor():
        view = base.add_document("断电手册", "guide", "manual", ["先断电", "再加油"])
        hits = base.search_hits("怎么断电", 1)
        assert hits[0]["text"] == "先断电"
        assert hits[0]["title"] == "断电手册"
        assert hits[0]["score"] > 0.9
        restored = KnowledgeBase(base.settings)
        restored._embedder = AxisEmbeddings()
        again = restored.search_hits("怎么断电", 1)
        assert again[0]["text"] == "先断电"
        assert base.delete_document(view["id"])
        assert base.search_hits("怎么断电", 5) == []
        with base._engine.connect() as conn:
            status = conn.execute(
                text("SELECT status FROM knowledge_doc WHERE doc_id = :doc_id"),
                {"doc_id": view["id"]},
            ).scalar()
        assert status == "deleted"


def test_empty_or_failed_search_does_not_return_plain_text(ai_settings):
    base = _base(ai_settings, "memory")
    with actor():
        base.add_document("手册", "guide", "manual", ["先断电", "再加油"])
        base._embed_or_none = lambda text: None
        assert base.search_hits("怎么断电", 5) == []

        def boom(*_args, **_kwargs):
            raise RuntimeError("down")

        base._embed_or_none = boom
        assert base.search_hits("怎么断电", 5) == []

    persistent = _base(ai_settings, "postgres")
    with actor():
        persistent.add_document("手册", "guide", "manual", ["先断电"])
        persistent._search_store = boom
        assert persistent.search_hits("怎么断电", 5) == []


def test_tenants_cannot_see_each_other(ai_settings):
    base = _base(ai_settings, "postgres")
    with actor("u1", "ta"):
        view = base.add_document("手册", "guide", "manual", ["先断电"])
        assert [item["title"] for item in base.list_documents()] == ["手册"]
        assert base.search_hits("怎么断电", 5)
    with actor("u2", "tb"):
        assert base.list_documents() == []
        assert base.search_hits("怎么断电", 5) == []
        assert base.delete_document(view["id"]) is False
    with actor("u3", "ta"):
        hidden = base.add_document("私有", "guide", "manual", ["先断电再确认"], visibility="private")
    with actor("u1", "ta"):
        titles = [item["title"] for item in base.list_documents()]
        assert "手册" in titles
        assert "私有" not in titles
        assert base.delete_document(hidden["id"]) is False
        assert base.delete_document(view["id"]) is True
        assert base.search_hits("怎么断电", 5) == []


def test_model_failure_keeps_the_passing_references(ai_settings):
    class Down:
        def invoke(self, _messages):
            raise RuntimeError("down")

    base = _base(ai_settings, "memory")
    base.chat_model = Down()
    with actor():
        base.add_document("手册", "guide", "manual", ["先断电"])
        result = base.ask("怎么断电", 5)
    assert result["abstained"] is False
    assert result["references"]
    assert result["references"][0]["chunkId"]
    assert "不可用" in result["answer"]


def test_knowledge_tool_returns_reference_objects(ai_settings):
    import json

    from app.agents.graph import SPECS, _SearchArgs, _knowledge_tools

    base = _base(ai_settings, "memory")
    with actor():
        base.add_document("手册", "guide", "manual", ["先断电"])
        tool = _knowledge_tools(base)[0]
        assert "tenant" not in _SearchArgs.model_fields
        assert "tenant_id" not in _SearchArgs.model_fields
        payload = json.loads(tool.invoke({"question": "怎么断电", "topK": 5}))
    assert isinstance(payload, list)
    assert payload[0]["chunkId"]
    assert payload[0]["docId"]
    assert payload[0]["title"] == "手册"
    assert "先断电" in payload[0]["text"]
    knowledge = next(item for item in SPECS if item.agent_id == "knowledge-agent")
    assert "[n]" in knowledge.rules
    others = [item.rules for item in SPECS if item.agent_id != "knowledge-agent"]
    assert all("知识库" not in rules for rules in others)


def test_ask_abstains_when_nothing_matches(ai_settings):
    base = _base(ai_settings, "memory")
    with actor():
        result = base.ask("库里没有的问题", 5)
        assert result["abstained"] is True
        assert result["references"] == []
        assert result["answer"] == ABSTAIN_TEXT
        with base._engine.connect() as conn:
            row = conn.execute(text("SELECT action, abstained, question FROM knowledge_audit")).mappings().one()
        assert row["action"] == "ask"
        assert row["abstained"] == 1
        assert "没有" in row["question"]


def test_plain_text_has_paragraph_numbers_and_long_text_overlaps():
    plain = _unstructured("手册", "先断电\n\n再挂牌")
    assert [item["page_no"] for item in plain] == [None, None]
    assert [item["para_no"] for item in plain] == [1, 2]
    marked = _unstructured("手册", "[[page:1]]\n\n先断电\n\n[[page:2]]\n\n再挂牌")
    assert [item["page_no"] for item in marked] == [1, 2]
    pieces = _unstructured("手册", "甲" * 900)
    assert len(pieces) == 2
    assert pieces[0]["para_no"] == pieces[1]["para_no"] == 1
    assert pieces[1]["char_start"] == 720
    assert pieces[0]["char_end"] - pieces[0]["char_start"] == 800


def test_ai_tables_do_not_use_the_business_database(ai_settings, monkeypatch):
    settings = ai_settings(vector_provider="postgres")
    assert urlparse(settings.postgres_uri).path == "/omes"
    assert settings.ai_postgres_uri.startswith("sqlite:")
    base = KnowledgeBase(settings)
    assert base._engine.dialect.name == "sqlite"
    store = SessionStore(settings.ai_postgres_uri)
    assert store._engine.dialect.name == "sqlite"

    monkeypatch.setattr("app.toolkits.database._engine", None)

    def fake_engine(url):
        return url

    monkeypatch.setattr("app.toolkits.database.app_engine", fake_engine)
    from app.toolkits.database import default_engine
    import app.toolkits.database as database

    try:
        assert urlparse(default_engine()).path == "/omes"
    finally:
        database._engine = None

    business = Settings(
        db_host="db.internal:5432",
        db_schema="omes",
        db_username="u",
        db_password="p",
        ai_db_name="omes",
        ai_database_url="",
    )
    try:
        ensure_ai_database(business)
        raise AssertionError("the business database must not be created")
    except BusinessError as ex:
        assert "同名" in str(ex)
    unsafe = Settings(
        db_host="db.internal:5432",
        db_schema="omes",
        db_username="u",
        db_password="p",
        ai_db_name="omes-ai",
        ai_database_url="",
    )
    try:
        _ = unsafe.ai_postgres_uri
        raise AssertionError("database names stay alphanumeric")
    except BusinessError as ex:
        assert "不合法" in str(ex)
    try:
        SessionStore(business.postgres_uri)
        raise AssertionError("session tables must not be created in omes")
    except BusinessError as ex:
        assert "禁止" in str(ex)


def test_create_database_names_only_the_ai_database(monkeypatch):
    captured = {}

    class Conn:
        def execute(self, statement, params=None):
            captured.setdefault("sql", []).append((str(statement), params))

            class Result:
                def first(self):
                    return None

            return Result()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Engine:
        def connect(self):
            return Conn()

        def dispose(self):
            captured["disposed"] = True

    def fake_engine(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return Engine()

    monkeypatch.setattr("app.ai_db.create_engine", fake_engine)
    settings = Settings(
        db_host="db.internal:5432",
        db_schema="omes",
        db_username="u",
        db_password="p",
        ai_db_name="omes_ai",
        ai_database_url="",
    )
    ensure_ai_database(settings)
    assert captured["kwargs"]["isolation_level"] == "AUTOCOMMIT"
    joined = "\n".join(item[0] for item in captured["sql"])
    assert 'CREATE DATABASE "omes_ai"' in joined
    assert "CREATE TABLE" not in joined
    assert 'CREATE DATABASE "omes"' not in joined
    assert "/postgres?" in captured["args"][0]
