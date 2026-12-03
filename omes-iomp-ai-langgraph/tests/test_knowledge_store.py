from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore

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
        qdrant_collection="kb-test",
        session_db=tmp_path / "sessions.db",
    ))
    base._embedder = AxisEmbeddings()
    return base


def test_memory_store_returns_the_closer_chunk(tmp_path):
    base = _base("memory", tmp_path)
    base.add_document("手册", "guide", "manual", ["先断电", "再加油"])
    hits = base.search_hits("怎么断电", 1)
    assert hits[0]["text"] == "先断电"
    assert hits[0]["title"] == "手册"
    assert hits[0]["score"] > 0.9


def test_qdrant_store_drops_inspection_points(tmp_path):
    base = _base("qdrant", tmp_path)
    base._store = QdrantVectorStore.construct_instance(
        embedding=base._embeddings(),
        client_options={"location": ":memory:"},
        collection_name="kb-test",
    )
    base.add_document("巡检", "inspection", "inspection", ["异常振动"])
    base.add_document("手册", "guide", "manual", ["先断电"])
    base.clear_inspection()
    hits = base.search_hits("怎么断电", 5)
    assert [hit["text"] for hit in hits] == ["先断电"]


def test_catalog_is_in_sqlite_and_reindex_keeps_other_cases(tmp_path):
    settings = Settings(
        internal_key="",
        vector_provider="memory",
        base_url="http://127.0.0.1:9/v1",
        session_db=tmp_path / "sessions.db",
    )
    base = KnowledgeBase(settings)
    base._embedder = AxisEmbeddings()
    base.add_document("手册", "guide", "manual", ["先断电"])
    base.add_document("旧巡检", "inspection", "inspection", ["旧振动"], "inspection:old")
    base.add_document("第一次", "inspection", "inspection", ["第一次振动"], "inspection:same")

    class Portal:
        def post(self, path, body=None, query=None):
            assert body["pageSize"] == 50
            assert body["recordTimeStart"]
            return {"code": 200, "data": [{
                "id": "same",
                "equipName": "泵",
                "equipSelfCode": "P1",
                "recordTime": "2026-12-01",
                "score": 80,
                "items": [{"itemName": "振动", "resultDesc": "偏大", "remark": ""}],
            }]}

    assert base.reindex(Portal(), 500) == 1
    titles = [item["title"] for item in base.list_documents()]
    assert "手册" in titles
    assert "旧巡检" in titles
    assert sum("泵" in item for item in titles) == 1
    hits = base.search_hits("偏大", 5)
    assert any("偏大" in hit["text"] for hit in hits)
    assert all("第一次振动" not in hit["text"] for hit in hits)

    restored = KnowledgeBase(settings)
    restored._embedder = AxisEmbeddings()
    assert "手册" in [item["title"] for item in restored.list_documents()]
    assert "旧巡检" in [item["title"] for item in restored.list_documents()]
    kept = next(item for item in restored.list_documents() if item["title"] == "手册")
    assert restored.delete_document(kept["id"])
    assert all(hit["text"] != "先断电" for hit in restored.search_hits("怎么断电", 5))
    again = KnowledgeBase(settings)
    assert all(item["title"] != "手册" for item in again.list_documents())


def test_delete_opens_the_vector_store_and_drops_by_doc_id(tmp_path):
    base = _base("qdrant", tmp_path)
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

    class Client:
        def delete(self, collection_name, points_selector):
            still_there = base._db.execute(
                "SELECT doc_id FROM knowledge_doc WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
            assert still_there is not None
            condition = points_selector.must[0]
            assert condition.key == "metadata.docId"
            assert condition.match.value == doc_id
            points[:] = [row for row in points if row["metadata"].get("docId") != doc_id]

    class Store:
        def __init__(self):
            self.client = Client()
            self.collection_name = "kb-test"

        def delete(self, ids=None, **kwargs):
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
    assert all(hit["text"] != "先断电" for hit in base.search_hits("怎么断电", 5))
