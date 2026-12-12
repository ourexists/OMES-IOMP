import io
import json
import logging
import math
import re
import threading
import time
import uuid
import zipfile
from xml.sax.saxutils import unescape

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
from sqlalchemy import text

from app.ai_db import connect_ai
from app.config import Settings
from app.context import operator_id, tenant_id
from app.errors import BusinessError
from app.toolkits.database import app_engine

logger = logging.getLogger(__name__)

MAX_BYTES = 8 * 1024 * 1024
MAX_XML_BYTES = 2 * 1024 * 1024
TEXT_EXTENSIONS = {"txt", "md", "markdown", "csv", "json"}
XML_CHAR_REF = re.compile(r"&#(x?)([0-9a-fA-F]+);")
CATEGORIES = {"fault", "standard", "guide", "asset", "inspection"}
CHUNK_LIMIT = 800
CHUNK_OVERLAP = 80
CANDIDATES = 20
QUESTION_LIMIT = 500
ABSTAIN_TEXT = "知识库没有足够依据回答。请换个问法，或先入库相关资料。"
PAGE_MARK = re.compile(r"\[\[page:(\d+)\]\]")
TOKEN = re.compile(r"[A-Za-z0-9_-]{4,}")

_DOC_COLUMNS = (
    ("tenant_id", "TEXT"),
    ("owner_id", "TEXT"),
    ("visibility", "TEXT"),
    ("status", "TEXT"),
    ("version", "INTEGER"),
    ("embed_model", "TEXT"),
    ("file_path", "TEXT"),
    ("page_count", "INTEGER"),
)
_CHUNK_COLUMNS = (
    ("tenant_id", "TEXT"),
    ("owner_id", "TEXT"),
    ("visibility", "TEXT"),
    ("status", "TEXT"),
    ("version", "INTEGER"),
    ("embed_model", "TEXT"),
    ("page_no", "INTEGER"),
    ("para_no", "INTEGER"),
    ("char_start", "INTEGER"),
    ("char_end", "INTEGER"),
)


def title_of(filename: str | None) -> str:
    name = (filename or "").replace("\\", "/").strip()
    slash = name.rfind("/")
    if slash >= 0:
        name = name[slash + 1:]
    dot = name.rfind(".")
    if dot > 0:
        name = name[:dot]
    name = name.strip()
    return name[:80]


def read_file(filename: str | None, data: bytes) -> str:
    if not data:
        raise BusinessError("请选择文件")
    if len(data) > MAX_BYTES:
        raise BusinessError("文件不能超过 8MB")
    extension = _extension(filename)
    if extension in TEXT_EXTENSIONS:
        text_value = _decode_text(data)
    elif extension == "docx":
        text_value = _read_docx(data)
    elif extension == "pdf":
        text_value = _read_pdf(data)
    elif extension in ("xlsx", "xlsm"):
        text_value = _read_xlsx(data)
    else:
        raise BusinessError("只支持 txt、md、csv、json、docx、pdf、xlsx")
    text_value = text_value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text_value:
        raise BusinessError("文件里没有可入库的文字")
    return text_value


class KnowledgeBase:
    """Document list is the knowledge_doc table in the AI database."""

    def __init__(self, settings: Settings, chat_model=None):
        self.settings = settings
        self.chat_model = chat_model
        self._lock = threading.Lock()
        self._docs: dict[str, dict] = {}
        self._plain: dict[str, Document] = {}
        self._vectors: dict[str, list[float]] = {}
        self._indexed: set[str] = set()
        self._store = None
        self._engine = app_engine(connect_ai(settings))
        _open_schema(self._engine)
        self._load_catalog()

    def provider_summary(self) -> str:
        if _persistent(self.settings):
            return "postgres (pgvector)"
        return "in-memory (langgraph-embedding)"

    def list_documents(self) -> list[dict]:
        tenant, owner = _actor()
        if not tenant:
            return []
        with self._lock:
            rows = [self._view(doc) for doc in self._docs.values() if _visible(doc, tenant, owner)]
        rows.sort(key=lambda item: item["createdAt"], reverse=True)
        return rows

    def delete_document(self, doc_id: str) -> bool:
        tenant, owner = _actor()
        if not tenant or not doc_id or not str(doc_id).strip():
            return False
        with self._lock:
            doc = self._docs.get(doc_id)
        if not _visible(doc, tenant, owner):
            return False
        with self._engine.begin() as conn:
            updated = conn.execute(
                text(
                    """
                    UPDATE knowledge_doc SET status = 'deleted'
                    WHERE doc_id = :doc_id AND tenant_id = :tenant AND status = 'published'
                      AND (COALESCE(visibility, 'tenant') = 'tenant' OR owner_id = :owner)
                    """
                ),
                {"doc_id": doc_id, "tenant": tenant, "owner": owner},
            )
            if updated.rowcount == 0:
                return False
            conn.execute(
                text(
                    """
                    UPDATE knowledge_chunk SET status = 'deleted'
                    WHERE doc_id = :doc_id AND tenant_id = :tenant AND status = 'published'
                    """
                ),
                {"doc_id": doc_id, "tenant": tenant},
            )
        with self._lock:
            current = self._docs.get(doc_id)
            if current is not None:
                current["status"] = "deleted"
                for chunk_id in current["chunkIds"]:
                    self._plain.pop(chunk_id, None)
                    self._vectors.pop(chunk_id, None)
                    self._indexed.discard(chunk_id)
        self._audit("delete", doc_id=doc_id)
        return True

    def add_document(
        self,
        title: str,
        category: str,
        source: str,
        chunks: list,
        doc_id: str | None = None,
        visibility: str = "tenant",
    ) -> dict | None:
        pieces = _as_pieces(chunks)
        if not pieces:
            return None
        tenant, owner = _actor()
        if visibility not in ("tenant", "private"):
            visibility = "tenant"
        if doc_id and doc_id in self._docs and not _visible(self._docs[doc_id], tenant, owner):
            raise BusinessError("知识不存在")
        if doc_id and doc_id in self._docs:
            self._drop_chunks(doc_id)
        pages = [piece["page_no"] for piece in pieces if piece.get("page_no")]
        doc = {
            "id": doc_id or str(uuid.uuid4()),
            "title": (title or "").strip() or "未命名资料",
            "category": category or "guide",
            "source": source or "manual",
            "createdAt": _millis(),
            "preview": "",
            "chunkIds": [],
            "chunks": [],
            "tenantId": tenant,
            "ownerId": owner,
            "visibility": visibility,
            "status": "published",
            "version": 1,
            "embedModel": self.settings.embed_model,
            "filePath": None,
            "pageCount": max(pages) if pages else None,
        }
        documents = []
        for piece in pieces:
            chunk_id = str(uuid.uuid4())
            doc["chunkIds"].append(chunk_id)
            doc["chunks"].append(piece["text"])
            if not doc["preview"]:
                doc["preview"] = piece["text"][:80]
            documents.append(Document(
                id=chunk_id,
                page_content=piece["text"],
                metadata={
                    "docId": doc["id"],
                    "title": doc["title"],
                    "source": doc["source"],
                    "chunkId": chunk_id,
                    "tenantId": tenant,
                    "ownerId": owner,
                    "visibility": visibility,
                    "status": "published",
                    "version": 1,
                    "embedModel": self.settings.embed_model,
                    "pageNo": piece.get("page_no"),
                    "paraNo": piece.get("para_no"),
                    "charStart": piece.get("char_start"),
                    "charEnd": piece.get("char_end"),
                },
            ))
        with self._lock:
            self._docs[doc["id"]] = doc
            for item in documents:
                self._plain[item.id] = item
            self._save_doc(doc)
            view = self._view(doc)
        self._index(documents)
        return view

    def search_hits(self, question: str, top_k: int) -> list[dict]:
        if question is None or not str(question).strip():
            return []
        tenant, owner = _actor()
        if not tenant:
            return []
        limit = self.settings.top_k if top_k is None or top_k <= 0 else top_k
        try:
            if _persistent(self.settings):
                candidates = self._search_store(str(question), tenant, owner)
            else:
                self._cover_plain()
                candidates = self._search_memory(str(question), tenant, owner)
        except Exception:
            logger.exception("knowledge search failed")
            return []
        return _finish(candidates, str(question), max(1, limit), self.settings.score_min)

    def search_texts(self, question: str, top_k: int) -> list[str]:
        return [hit["text"] for hit in self.search_hits(question, top_k) if hit.get("text")]

    def record_search(self, question: str, hits: list[dict]) -> None:
        self._audit(
            "search",
            question=question,
            hit_ids=[hit.get("chunkId") for hit in hits or []],
            abstained=not hits,
        )

    def ingest(self, body: dict) -> int:
        from app.context import current_operator, current_tenant

        current_operator()
        current_tenant()
        docs = _documents(body)
        if not docs:
            raise BusinessError("没有可入库的内容")
        first = docs[0]["text"] if isinstance(docs[0], dict) else str(docs[0])
        stored = self.add_document(_document_title(body, first), _category(body), "manual", docs)
        if stored is None:
            raise BusinessError("没有可入库的内容")
        self._audit("ingest", doc_id=stored["id"])
        return len(docs)

    def ask(self, question: str, top_k: int | None) -> dict:
        limit = self.settings.top_k if top_k is None or top_k <= 0 else top_k
        hits = self.search_hits(question, limit)
        if not hits:
            self._audit("ask", question=question, hit_ids=[], abstained=True)
            return {"answer": ABSTAIN_TEXT, "references": [], "abstained": True}
        context = []
        for index, hit in enumerate(hits, start=1):
            title = hit.get("title") or ""
            head = f"[{index}] " + (title + "\n" if title else "")
            context.append(head + (hit.get("text") or "") + "\n---\n")
        prompt = (
            "你是制造业设备点检与运维专家。只根据下面的知识片段回答，步骤要能在现场执行。"
            "用 [1][2] 标明引用，编号与片段顺序一致。知识不够时直接说明，不要编造案例。\n\n问题："
            + question + "\n\n知识片段：\n" + "".join(context)
        )
        answer = ""
        unavailable = self.chat_model is None
        if self.chat_model is not None:
            try:
                response = self.chat_model.invoke([HumanMessage(content=prompt)])
                answer = getattr(response, "content", "") or ""
                if not isinstance(answer, str):
                    answer = str(answer)
                unavailable = False
            except Exception:
                logger.exception("knowledge model failed")
                unavailable = True
        if unavailable:
            answer = "模型暂不可用，请先查看命中的知识片段。"
        self._audit("ask", question=question, hit_ids=[hit.get("chunkId") for hit in hits], abstained=False)
        return {"answer": answer, "references": hits, "abstained": False}

    def _view(self, doc: dict) -> dict:
        return {
            "id": doc["id"],
            "title": doc["title"],
            "category": doc["category"],
            "source": doc["source"],
            "chunkCount": len(doc["chunkIds"]),
            "createdAt": doc["createdAt"],
            "preview": doc["preview"],
            "status": doc.get("status") or "published",
            "version": int(doc.get("version") or 1),
            "visibility": doc.get("visibility") or "tenant",
        }

    def _embeddings(self):
        embedder = getattr(self, "_embedder", None)
        if embedder is not None:
            return embedder
        from app.config import ollama_host

        host = ollama_host(self.settings.base_url)
        if host:
            from langchain_ollama import OllamaEmbeddings

            embedder = OllamaEmbeddings(
                model=self.settings.embed_model,
                base_url=host,
                client_kwargs={"timeout": 30},
            )
        else:
            from langchain_openai import OpenAIEmbeddings

            embedder = OpenAIEmbeddings(
                model=self.settings.embed_model,
                api_key=self.settings.api_key or "docker",
                base_url=self.settings.base_url,
                timeout=30,
                check_embedding_ctx_length=False,
            )
        self._embedder = embedder
        return embedder

    def _embed_or_none(self, text_value: str):
        if not text_value or not str(text_value).strip():
            return None
        try:
            return [float(item) for item in self._embeddings().embed_query(text_value)]
        except Exception:
            logger.exception("knowledge embedding failed")
            return None

    def _vector_store(self):
        if self._store is None:
            self._store = PgChunkStore(self._engine, self._embeddings())
        return self._store

    def _index(self, documents: list[Document]) -> bool:
        if not documents:
            return True
        try:
            vectors = self._embeddings().embed_documents([doc.page_content for doc in documents])
            if len(vectors) != len(documents):
                return False
            cleaned = []
            for doc, vector in zip(documents, vectors):
                values = [float(item) for item in vector]
                if not doc.id or not values:
                    return False
                self._vectors[doc.id] = values
                cleaned.append(values)
            if _persistent(self.settings):
                self._vector_store().add_documents(documents, cleaned)
            self._indexed.update(doc.id for doc in documents if doc.id)
            return True
        except Exception:
            logger.exception("knowledge index failed")
            return False

    def _cover_plain(self) -> None:
        if _persistent(self.settings):
            return
        with self._lock:
            missing = [item for item in self._plain.values() if item.id not in self._indexed]
        if missing:
            self._index(missing)

    def _load_catalog(self) -> None:
        with self._engine.connect() as conn:
            rows = conn.execute(text("SELECT * FROM knowledge_doc")).mappings().all()
        for row in rows:
            try:
                chunk_ids = json.loads(row["chunk_ids"])
                chunks = json.loads(row["chunks"])
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
            if not isinstance(chunk_ids, list) or not isinstance(chunks, list):
                continue
            doc = {
                "id": row["doc_id"],
                "title": row["title"],
                "category": row["category"],
                "source": row["source"],
                "createdAt": row["created_at"],
                "preview": row["preview"],
                "chunkIds": [str(item) for item in chunk_ids],
                "chunks": [str(item) for item in chunks],
                "tenantId": row.get("tenant_id") or "",
                "ownerId": row.get("owner_id") or "",
                "visibility": row.get("visibility") or "tenant",
                "status": row.get("status") or "published",
                "version": int(row.get("version") or 1),
                "embedModel": row.get("embed_model") or "",
                "filePath": row.get("file_path"),
                "pageCount": row.get("page_count"),
            }
            self._docs[doc["id"]] = doc
            if doc["status"] != "published":
                continue
            for chunk_id, chunk in zip(doc["chunkIds"], doc["chunks"]):
                self._plain[chunk_id] = Document(
                    id=chunk_id,
                    page_content=chunk,
                    metadata={
                        "docId": doc["id"],
                        "title": doc["title"],
                        "source": doc["source"],
                        "chunkId": chunk_id,
                        "tenantId": doc["tenantId"],
                        "ownerId": doc["ownerId"],
                        "visibility": doc["visibility"],
                        "status": doc["status"],
                        "version": doc["version"],
                        "pageNo": None,
                        "paraNo": None,
                    },
                )

    def _save_doc(self, doc: dict) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO knowledge_doc (
                        doc_id, title, category, source, created_at, preview, chunk_ids, chunks,
                        tenant_id, owner_id, visibility, status, version, embed_model, file_path, page_count
                    ) VALUES (
                        :doc_id, :title, :category, :source, :created_at, :preview, :chunk_ids, :chunks,
                        :tenant_id, :owner_id, :visibility, :status, :version, :embed_model, :file_path, :page_count
                    )
                    ON CONFLICT(doc_id) DO UPDATE SET
                        title = excluded.title,
                        category = excluded.category,
                        source = excluded.source,
                        created_at = excluded.created_at,
                        preview = excluded.preview,
                        chunk_ids = excluded.chunk_ids,
                        chunks = excluded.chunks,
                        tenant_id = excluded.tenant_id,
                        owner_id = excluded.owner_id,
                        visibility = excluded.visibility,
                        status = excluded.status,
                        version = excluded.version,
                        embed_model = excluded.embed_model,
                        file_path = excluded.file_path,
                        page_count = excluded.page_count
                    """
                ),
                {
                    "doc_id": doc["id"],
                    "title": doc["title"],
                    "category": doc["category"],
                    "source": doc["source"],
                    "created_at": doc["createdAt"],
                    "preview": doc["preview"],
                    "chunk_ids": json.dumps(doc["chunkIds"], ensure_ascii=False),
                    "chunks": json.dumps(doc["chunks"], ensure_ascii=False),
                    "tenant_id": doc.get("tenantId") or "",
                    "owner_id": doc.get("ownerId") or "",
                    "visibility": doc.get("visibility") or "tenant",
                    "status": doc.get("status") or "published",
                    "version": int(doc.get("version") or 1),
                    "embed_model": doc.get("embedModel") or "",
                    "file_path": doc.get("filePath"),
                    "page_count": doc.get("pageCount"),
                },
            )

    def _drop_chunks(self, doc_id: str) -> None:
        doc = self._docs.get(doc_id) or {}
        with self._engine.begin() as conn:
            conn.execute(text("DELETE FROM knowledge_chunk WHERE doc_id = :doc_id"), {"doc_id": doc_id})
        for chunk_id in doc.get("chunkIds") or []:
            self._plain.pop(chunk_id, None)
            self._vectors.pop(chunk_id, None)
            self._indexed.discard(chunk_id)

    def _search_store(self, question: str, tenant: str, owner: str) -> list[dict]:
        vector = self._embed_or_none(question)
        if not vector:
            return []
        return self._vector_store().search(vector, tenant, owner, float(self.settings.score_min))

    def _search_memory(self, question: str, tenant: str, owner: str) -> list[dict]:
        vector = self._embed_or_none(question)
        if not vector:
            return []
        scored = []
        with self._lock:
            items = list(self._plain.items())
            docs = dict(self._docs)
            vectors = dict(self._vectors)
        for chunk_id, document in items:
            meta = document.metadata or {}
            parent = docs.get(meta.get("docId"))
            if not _visible(parent, tenant, owner):
                continue
            if int(meta.get("version") or 0) != int(parent.get("version") or 0):
                continue
            stored = vectors.get(chunk_id)
            if not stored:
                continue
            score = _cosine(vector, stored)
            if score < float(self.settings.score_min):
                continue
            scored.append((score, _reference(
                chunk_id,
                parent["id"],
                parent["title"],
                document.page_content,
                parent.get("version"),
                meta.get("pageNo"),
                meta.get("paraNo"),
                score,
            )))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:CANDIDATES]]

    def _audit(self, action: str, doc_id: str | None = None, question: str | None = None, hit_ids=None, abstained: bool = False) -> None:
        tenant, operator = _actor()
        question_text = None
        if question is not None:
            question_text = str(question).strip()[:QUESTION_LIMIT]
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO knowledge_audit (
                        audit_id, tenant_id, operator_id, action, doc_id, question,
                        hit_chunk_ids, abstained, created_at
                    ) VALUES (
                        :audit_id, :tenant_id, :operator_id, :action, :doc_id, :question,
                        :hit_chunk_ids, :abstained, :created_at
                    )
                    """
                ),
                {
                    "audit_id": str(uuid.uuid4()),
                    "tenant_id": tenant,
                    "operator_id": operator,
                    "action": action,
                    "doc_id": doc_id,
                    "question": question_text,
                    "hit_chunk_ids": json.dumps([item for item in (hit_ids or []) if item], ensure_ascii=False),
                    "abstained": 1 if abstained else 0,
                    "created_at": _millis(),
                },
            )


def _open_schema(engine) -> None:
    postgres = engine.dialect.name.startswith("postgres")
    embedding = "vector" if postgres else "TEXT"
    with engine.begin() as conn:
        conn.execute(text(
            """
            CREATE TABLE IF NOT EXISTS knowledge_doc (
                doc_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                source TEXT NOT NULL,
                created_at BIGINT NOT NULL,
                preview TEXT NOT NULL,
                chunk_ids TEXT NOT NULL,
                chunks TEXT NOT NULL,
                tenant_id TEXT,
                owner_id TEXT,
                visibility TEXT,
                status TEXT,
                version INTEGER,
                embed_model TEXT,
                file_path TEXT,
                page_count INTEGER
            )
            """
        ))
        _ensure_columns(conn, "knowledge_doc", _DOC_COLUMNS, postgres)
        if postgres:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text(
            f"""
            CREATE TABLE IF NOT EXISTS knowledge_chunk (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                content TEXT NOT NULL,
                embedding {embedding},
                tenant_id TEXT,
                owner_id TEXT,
                visibility TEXT,
                status TEXT,
                version INTEGER,
                embed_model TEXT,
                page_no INTEGER,
                para_no INTEGER,
                char_start INTEGER,
                char_end INTEGER
            )
            """
        ))
        _ensure_columns(conn, "knowledge_chunk", _CHUNK_COLUMNS, postgres)
        conn.execute(text("CREATE INDEX IF NOT EXISTS knowledge_chunk_doc ON knowledge_chunk (doc_id)"))
        conn.execute(text(
            """
            CREATE TABLE IF NOT EXISTS knowledge_audit (
                audit_id TEXT PRIMARY KEY,
                tenant_id TEXT,
                operator_id TEXT,
                action TEXT NOT NULL,
                doc_id TEXT,
                question TEXT,
                hit_chunk_ids TEXT,
                abstained INTEGER NOT NULL DEFAULT 0,
                created_at BIGINT NOT NULL
            )
            """
        ))


def _ensure_columns(conn, table: str, columns, postgres: bool) -> None:
    if postgres:
        for name, typedef in columns:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {typedef}"))
        return
    existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})"))}
    for name, typedef in columns:
        if name not in existing:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {typedef}"))


def _persistent(settings: Settings) -> bool:
    return settings.vector_provider != "memory"


class PgChunkStore:
    def __init__(self, engine, embeddings):
        self.engine = engine
        self.embeddings = embeddings
        self._postgres = engine.dialect.name.startswith("postgres")

    def add_documents(self, documents: list[Document], vectors: list[list[float]]) -> None:
        cast = "CAST(:embedding AS vector)" if self._postgres else ":embedding"
        with self.engine.begin() as conn:
            for doc, vector in zip(documents, vectors):
                meta = doc.metadata or {}
                stored = _vector_literal(vector) if self._postgres else json.dumps(vector)
                conn.execute(
                    text(
                        f"""
                        INSERT INTO knowledge_chunk (
                            chunk_id, doc_id, title, source, content, embedding,
                            tenant_id, owner_id, visibility, status, version, embed_model,
                            page_no, para_no, char_start, char_end
                        ) VALUES (
                            :chunk_id, :doc_id, :title, :source, :content, {cast},
                            :tenant_id, :owner_id, :visibility, :status, :version, :embed_model,
                            :page_no, :para_no, :char_start, :char_end
                        )
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            doc_id = excluded.doc_id,
                            title = excluded.title,
                            source = excluded.source,
                            content = excluded.content,
                            embedding = excluded.embedding,
                            tenant_id = excluded.tenant_id,
                            owner_id = excluded.owner_id,
                            visibility = excluded.visibility,
                            status = excluded.status,
                            version = excluded.version,
                            embed_model = excluded.embed_model,
                            page_no = excluded.page_no,
                            para_no = excluded.para_no,
                            char_start = excluded.char_start,
                            char_end = excluded.char_end
                        """
                    ),
                    {
                        "chunk_id": doc.id,
                        "doc_id": str(meta.get("docId") or ""),
                        "title": str(meta.get("title") or ""),
                        "source": str(meta.get("source") or ""),
                        "content": doc.page_content or "",
                        "embedding": stored,
                        "tenant_id": str(meta.get("tenantId") or ""),
                        "owner_id": str(meta.get("ownerId") or ""),
                        "visibility": str(meta.get("visibility") or "tenant"),
                        "status": str(meta.get("status") or "published"),
                        "version": int(meta.get("version") or 1),
                        "embed_model": str(meta.get("embedModel") or ""),
                        "page_no": meta.get("pageNo"),
                        "para_no": meta.get("paraNo"),
                        "char_start": meta.get("charStart"),
                        "char_end": meta.get("charEnd"),
                    },
                )

    def search(self, vector: list[float], tenant: str, owner: str, score_min: float) -> list[dict]:
        if not tenant:
            return []
        if self._postgres:
            return self._search_postgres(vector, tenant, owner, score_min)
        return self._search_sqlite(vector, tenant, owner, score_min)

    def _search_postgres(self, vector, tenant, owner, score_min) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT c.chunk_id, c.doc_id, c.title, c.content, c.version, c.page_no, c.para_no,
                           1 - (c.embedding <=> CAST(:embedding AS vector)) AS score
                    FROM knowledge_chunk AS c
                    JOIN knowledge_doc AS d ON d.doc_id = c.doc_id
                    WHERE c.tenant_id = :tenant
                      AND d.tenant_id = :tenant
                      AND c.status = 'published'
                      AND d.status = 'published'
                      AND c.version = d.version
                      AND (c.visibility = 'tenant' OR c.owner_id = :owner)
                      AND (d.visibility = 'tenant' OR d.owner_id = :owner)
                      AND 1 - (c.embedding <=> CAST(:embedding AS vector)) >= :score_min
                    ORDER BY c.embedding <=> CAST(:embedding AS vector)
                    LIMIT :k
                    """
                ),
                {
                    "embedding": _vector_literal(vector),
                    "tenant": tenant,
                    "owner": owner,
                    "score_min": score_min,
                    "k": CANDIDATES,
                },
            ).mappings().all()
        return [
            _reference(
                row["chunk_id"], row["doc_id"], row["title"], row["content"],
                row["version"], row["page_no"], row["para_no"], row["score"],
            )
            for row in rows
            if row["content"]
        ]

    def _search_sqlite(self, vector, tenant, owner, score_min) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT c.chunk_id, c.doc_id, c.title, c.content, c.version, c.page_no, c.para_no, c.embedding
                    FROM knowledge_chunk AS c
                    JOIN knowledge_doc AS d ON d.doc_id = c.doc_id
                    WHERE c.tenant_id = :tenant
                      AND d.tenant_id = :tenant
                      AND c.status = 'published'
                      AND d.status = 'published'
                      AND c.version = d.version
                      AND (c.visibility = 'tenant' OR c.owner_id = :owner)
                      AND (d.visibility = 'tenant' OR d.owner_id = :owner)
                    """
                ),
                {"tenant": tenant, "owner": owner},
            ).mappings().all()
        scored = []
        for row in rows:
            if not row["content"]:
                continue
            score = _cosine(vector, _load_vector(row["embedding"]))
            if score < score_min:
                continue
            scored.append((score, _reference(
                row["chunk_id"], row["doc_id"], row["title"], row["content"],
                row["version"], row["page_no"], row["para_no"], score,
            )))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [item[1] for item in scored[:CANDIDATES]]


def _vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{item:.8g}" for item in values) + "]"


def _load_vector(value) -> list[float]:
    if value is None:
        return []
    if isinstance(value, list):
        return [float(item) for item in value]
    text_value = str(value).strip()
    if not text_value:
        return []
    if text_value.startswith("["):
        try:
            parsed = json.loads(text_value)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [float(item) for item in parsed]
        inner = text_value.strip("[]")
        if not inner:
            return []
        return [float(part) for part in inner.split(",") if part.strip()]
    return []


def _reference(chunk_id, doc_id, title, content, version, page_no, para_no, score) -> dict:
    return {
        "chunkId": chunk_id,
        "docId": doc_id,
        "title": title,
        "version": int(version or 1),
        "pageNo": _optional_int(page_no),
        "paraNo": _optional_int(para_no),
        "score": float(score or 0),
        "text": content or "",
    }


def _optional_int(value):
    if value is None or value == "":
        return None
    return int(value)


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _finish(hits: list[dict], question: str, top_k: int, score_min: float) -> list[dict]:
    tokens = [item.lower() for item in TOKEN.findall(question or "")]
    best = {}
    for hit in hits:
        if float(hit.get("score") or 0) < score_min:
            continue
        body = hit.get("text") or ""
        if tokens and not any(token in body.lower() for token in tokens):
            continue
        doc_id = hit.get("docId")
        current = best.get(doc_id)
        if current is None or float(hit["score"]) > float(current["score"]):
            best[doc_id] = hit
    ranked = sorted(best.values(), key=lambda item: float(item["score"]), reverse=True)
    return ranked[:top_k]


def _actor() -> tuple[str, str]:
    return str(tenant_id.get() or "").strip(), str(operator_id.get() or "").strip()


def _visible(doc: dict | None, tenant: str, owner: str) -> bool:
    if not doc or not tenant:
        return False
    if (doc.get("tenantId") or "") != tenant:
        return False
    if (doc.get("status") or "") != "published":
        return False
    if (doc.get("visibility") or "tenant") == "tenant":
        return True
    return bool(owner) and doc.get("ownerId") == owner


def _millis() -> int:
    return int(time.time() * 1000)


def _documents(body: dict | None) -> list:
    if not body:
        return []
    kind = str(body.get("knowledgeType") or "unstructured").strip().lower()
    if kind == "structured":
        return _structured(body.get("sourceName"), body.get("structuredContent"))
    return _unstructured(body.get("sourceName"), body.get("textContent"))


def _structured(source_name, content) -> list[dict]:
    if content is None or not str(content).strip():
        return []
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as ex:
        raise BusinessError("结构化知识解析失败，请确认是合法JSON对象或JSON数组") from ex
    rows = parsed if isinstance(parsed, list) else [parsed]
    docs = []
    para_no = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        para_no += 1
        lines = [f"来源: {source_name or 'structured'}"]
        lines.extend(f"{key}: {value}" for key, value in row.items())
        body = "\n".join(lines)
        for piece, start, end in _windows(body):
            docs.append({
                "text": piece,
                "page_no": None,
                "para_no": para_no,
                "char_start": start,
                "char_end": end,
            })
    return docs


def _unstructured(source_name, content) -> list[dict]:
    if content is None or not str(content).strip():
        return []
    text_value = str(content).replace("\r\n", "\n").replace("\r", "\n")
    label = source_name or "unstructured"
    chunks = []
    page_no = None
    para_no = 0
    for origin, raw in _paragraphs(text_value):
        marks = list(PAGE_MARK.finditer(raw))
        if marks:
            page_no = int(marks[-1].group(1))
        body = PAGE_MARK.sub("", raw).strip()
        if not body:
            continue
        para_no += 1
        found = raw.find(body)
        base = origin + (found if found >= 0 else 0)
        for piece, start, end in _windows(body):
            chunks.append({
                "text": f"来源: {label}\n段落序号: {para_no}\n{piece}",
                "page_no": page_no,
                "para_no": para_no,
                "char_start": base + start,
                "char_end": base + end,
            })
    return chunks


def _paragraphs(content: str):
    pattern = re.compile(r"\n\s*\n")
    start = 0
    for match in pattern.finditer(content):
        yield start, content[start:match.start()]
        start = match.end()
    yield start, content[start:]


def _windows(text_value: str) -> list[tuple[str, int, int]]:
    if len(text_value) <= CHUNK_LIMIT:
        return [(text_value, 0, len(text_value))]
    pieces = []
    start = 0
    while start < len(text_value):
        end = min(len(text_value), start + CHUNK_LIMIT)
        pieces.append((text_value[start:end], start, end))
        if end >= len(text_value):
            break
        next_start = end - CHUNK_OVERLAP
        if next_start <= start:
            next_start = start + 1
        start = next_start
    return pieces


def _as_pieces(chunks) -> list[dict]:
    pieces = []
    for index, item in enumerate(chunks or [], start=1):
        if isinstance(item, str):
            body = item.strip()
            if not body:
                continue
            pieces.append({
                "text": body,
                "page_no": None,
                "para_no": index,
                "char_start": None,
                "char_end": None,
            })
            continue
        if not isinstance(item, dict):
            continue
        body = str(item.get("text") or "").strip()
        if not body:
            continue
        pieces.append({
            "text": body,
            "page_no": item.get("page_no"),
            "para_no": item.get("para_no") if item.get("para_no") is not None else index,
            "char_start": item.get("char_start"),
            "char_end": item.get("char_end"),
        })
    return pieces


def _category(body: dict) -> str:
    category = str(body.get("category") or "").strip().lower()
    return category if category in CATEGORIES else "guide"


def _document_title(body: dict, first: str) -> str:
    source = str(body.get("sourceName") or "").strip()
    if source:
        return source[:80]
    for line in str(first or "").splitlines():
        trimmed = line.strip()
        if trimmed and not trimmed.startswith("来源:") and not trimmed.startswith("段落序号:"):
            return trimmed[:40]
    return "未命名资料"



def _extension(filename: str | None) -> str:
    name = (filename or "").strip().lower().replace("\\", "/")
    slash = max(name.rfind("/"), name.rfind("\\"))
    if slash >= 0:
        name = name[slash + 1:]
    dot = name.rfind(".")
    if dot <= 0 or dot == len(name) - 1:
        return ""
    return name[dot + 1:]


def _decode_text(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16-le")
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16-be")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


def _read_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            xml = archive.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile) as ex:
        raise BusinessError("文件无法读取，请确认是 txt、md 或 docx") from ex
    if len(xml) > MAX_XML_BYTES:
        raise BusinessError("文档正文过长")
    return _docx_xml_to_text(xml.decode("utf-8", errors="replace"))


def _docx_xml_to_text(xml: str) -> str:
    text = (
        xml.replace("</w:tr>", "\n")
        .replace("</w:p>", "\n")
        .replace("</w:tc>", "\t")
        .replace("<w:tab/>", "\t")
        .replace("<w:tab />", "\t")
        .replace("<w:br/>", "\n")
        .replace("<w:br />", "\n")
    )
    text = re.sub(r"<[^>]+>", "", text)
    return _unescape_xml(text)


def _unescape_xml(text: str) -> str:
    def replace(match: re.Match) -> str:
        try:
            code_point = int(match.group(2), 16 if match.group(1) else 10)
            if 0 <= code_point <= 0x10FFFF:
                return chr(code_point)
        except ValueError:
            return match.group(0)
        return match.group(0)

    return unescape(XML_CHAR_REF.sub(replace, text))


def _read_xlsx(data: bytes) -> str:
    # shortcut: dates stay as Excel serial numbers; only the first 50 columns are kept
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            shared = _shared_strings(archive)
            names = sorted(
                name for name in archive.namelist()
                if name.startswith("xl/worksheets/") and name.endswith(".xml")
            )
            parts = []
            for name in names:
                xml = archive.read(name)
                if len(xml) > MAX_XML_BYTES:
                    raise BusinessError("文档正文过长")
                text = _sheet_text(xml.decode("utf-8", errors="replace"), shared)
                if text.strip():
                    parts.append(text.strip())
    except BusinessError:
        raise
    except (KeyError, zipfile.BadZipFile) as ex:
        raise BusinessError("文件无法读取，请确认是有效的 Excel") from ex
    return "\n\n".join(parts)


def _shared_strings(archive) -> list[str]:
    try:
        xml = archive.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    if len(xml) > MAX_XML_BYTES:
        raise BusinessError("文档正文过长")
    items = []
    for block in re.findall(r"<si\b[^>]*>(.*?)</si>", xml.decode("utf-8", errors="replace"), flags=re.S):
        pieces = re.findall(r"<t\b[^>]*>(.*?)</t>", block, flags=re.S)
        items.append(_unescape_xml("".join(pieces)))
    return items


def _sheet_text(xml: str, shared: list[str]) -> str:
    rows: dict[int, dict[int, str]] = {}
    for attrs, body in re.findall(r"<c\b([^>]*)>(.*?)</c>", xml, flags=re.S):
        ref = re.search(r'\br="([A-Za-z]+)(\d+)"', attrs)
        if not ref:
            continue
        col = _col_index(ref.group(1))
        if col >= 50:
            continue
        kind = re.search(r'\bt="([^"]+)"', attrs)
        rows.setdefault(int(ref.group(2)), {})[col] = _cell_value(body, kind.group(1) if kind else "", shared)
    lines = []
    for row in sorted(rows):
        cells = rows[row]
        width = min(max(cells) + 1, 50)
        lines.append("\t".join(cells.get(index, "") for index in range(width)))
    return "\n".join(lines)


def _cell_value(body: str, kind: str, shared: list[str]) -> str:
    if kind == "inlineStr":
        pieces = re.findall(r"<t\b[^>]*>(.*?)</t>", body, flags=re.S)
        return _unescape_xml("".join(pieces))
    match = re.search(r"<v>(.*?)</v>", body, flags=re.S)
    if not match:
        return ""
    raw = _unescape_xml(match.group(1))
    if kind == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    return raw


def _col_index(letters: str) -> int:
    number = 0
    for char in letters.upper():
        number = number * 26 + (ord(char) - 64)
    return number - 1


def _read_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
        from pypdf.errors import FileNotDecryptedError
    except ImportError as ex:
        raise BusinessError("文件无法读取，请确认是有效的 PDF") from ex
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise BusinessError("PDF 有密码，无法读取")
        parts = []
        for index, page in enumerate(reader.pages, start=1):
            body = (page.extract_text() or "").strip()
            parts.append(f"[[page:{index}]]\n{body}" if body else f"[[page:{index}]]")
        return "\n\n".join(parts)
    except BusinessError:
        raise
    except FileNotDecryptedError as ex:
        raise BusinessError("PDF 有密码，无法读取") from ex
    except Exception as ex:
        message = str(ex).lower()
        if "password" in message or "decrypt" in message:
            raise BusinessError("PDF 有密码，无法读取") from ex
        raise BusinessError("文件无法读取，请确认是有效的 PDF") from ex
