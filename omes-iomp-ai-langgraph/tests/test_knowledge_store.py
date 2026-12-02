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


def _base(provider: str) -> KnowledgeBase:
    base = KnowledgeBase(Settings(
        internal_key="",
        vector_provider=provider,
        base_url="http://127.0.0.1:9/v1",
        qdrant_collection="kb-test",
    ))
    base._embedder = AxisEmbeddings()
    return base


def test_memory_store_returns_the_closer_chunk():
    base = _base("memory")
    base.add_document("手册", "guide", "manual", ["先断电", "再加油"])
    hits = base.search_hits("怎么断电", 1)
    assert hits[0]["text"] == "先断电"
    assert hits[0]["title"] == "手册"
    assert hits[0]["score"] > 0.9


def test_qdrant_store_drops_inspection_points():
    base = _base("qdrant")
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
