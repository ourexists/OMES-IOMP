from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from sqlalchemy import text

from app.config import Settings
from app.knowledge import KnowledgeBase


class AxisEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        if "断电" in text:
            return [1.0, 0.0]
        return [0.0, 1.0]


def _base(provider: str, tmp_path) -> KnowledgeBase:
    base = KnowledgeBase(Settings(
        internal_key="",
        vector_provider=provider,
        base_url="http://127.0.0.1:9/v1",
    ))
    base._embedder = AxisEmbeddings()
    return base


def test_memory_store_returns_the_closer_chunk(tmp_path):
    base = _base("memory", tmp_path)
    view = base.add_document("手册", "guide", "manual", ["先断电", "再加油"])
    try:
        hits = base.search_hits("怎么断电", 1)
        assert hits[0]["text"] == "先断电"
        assert hits[0]["title"] == "手册"
        assert hits[0]["score"] > 0.9
    finally:
        if view is not None:
            base.delete_document(view["id"])


def test_catalog_keeps_manual_and_inspection_cases(tmp_path):
    settings = Settings(
        internal_key="",
        vector_provider="memory",
        base_url="http://127.0.0.1:9/v1",
    )
    base = KnowledgeBase(settings)
    base._embedder = AxisEmbeddings()
    base.add_document("手册", "guide", "manual", ["先断电"])
    base.add_document("旧巡检", "inspection", "inspection", ["旧振动"], "inspection:old")

    restored = KnowledgeBase(settings)
    restored._embedder = AxisEmbeddings()
    titles = [item["title"] for item in restored.list_documents()]
    assert "手册" in titles
    assert "旧巡检" in titles
    kept = next(item for item in restored.list_documents() if item["title"] == "手册")
    assert restored.delete_document(kept["id"])
    assert all(hit.get("docId") != kept["id"] for hit in restored.search_hits("怎么断电", 5))
    again = KnowledgeBase(settings)
    titles = [item["title"] for item in again.list_documents()]
    assert "手册" not in titles
    assert "旧巡检" in titles


def test_delete_opens_the_vector_store_and_drops_by_doc_id(tmp_path):
    base = _base("postgres", tmp_path)
    doc_id = "doc-1"
    doc = {
        "id": doc_id,
        "title": "手册",
        "category": "guide",
        "source": "manual",
        "createdAt": 1,
        "preview": "先断电",
        "chunkIds": ["c1"],
        "chunks": ["先断电"],
    }
    base._docs[doc_id] = doc
    base._plain["c1"] = Document(
        id="c1",
        page_content="先断电",
        metadata={"docId": doc_id, "title": "手册", "source": "manual"},
    )
    base._save_doc(doc)
    assert base._store is None
    points = [{
        "text": "先断电",
        "metadata": {"docId": doc_id, "title": "手册", "source": "manual"},
    }]
    opened = {"n": 0}

    class Store:
        def delete_doc(self, dropped_id):
            with base._engine.connect() as conn:
                still_there = conn.execute(
                    text("SELECT doc_id FROM knowledge_doc WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                ).first()
            assert still_there is not None
            assert dropped_id == doc_id
            points[:] = [row for row in points if row["metadata"].get("docId") != dropped_id]

        def delete(self, ids=None):
            return None

        def similarity_search_with_score(self, question, k):
            return [
                (Document(page_content=row["text"], metadata=row["metadata"]), 1.0)
                for row in points[:k]
            ]

    def open_store():
        opened["n"] += 1
        if base._store is None:
            base._store = Store()
        return base._store

    base._vector_store = open_store
    assert base.delete_document(doc_id)
    assert opened["n"] == 1
    assert points == []
    assert all(hit.get("docId") != doc_id for hit in base.search_hits("怎么断电", 5))


def test_postgres_store_returns_the_closer_chunk(tmp_path):
    base = _base("postgres", tmp_path)
    view = None
    try:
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
        assert all(hit.get("docId") != view["id"] for hit in base.search_hits("怎么断电", 5))
    finally:
        if view is not None:
            base.delete_document(view["id"])
