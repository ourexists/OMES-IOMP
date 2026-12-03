import io
import json
import re
import threading
import time
import uuid
import zipfile
from xml.sax.saxutils import unescape

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
from langchain_core.vectorstores import InMemoryVectorStore
from sqlalchemy import text

from app.config import Settings, ollama_host
from app.errors import BusinessError
from app.toolkits.database import app_engine

MAX_BYTES = 8 * 1024 * 1024
MAX_XML_BYTES = 2 * 1024 * 1024
TEXT_EXTENSIONS = {"txt", "md", "markdown", "csv", "json"}
XML_CHAR_REF = re.compile(r"&#(x?)([0-9a-fA-F]+);")
CATEGORIES = {"fault", "standard", "guide", "asset", "inspection"}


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
        text = _decode_text(data)
    elif extension == "docx":
        text = _read_docx(data)
    elif extension == "pdf":
        text = _read_pdf(data)
    elif extension in ("xlsx", "xlsm"):
        text = _read_xlsx(data)
    else:
        raise BusinessError("只支持 txt、md、csv、json、docx、pdf、xlsx")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise BusinessError("文件里没有可入库的文字")
    return text


class KnowledgeBase:
    """Document list is the knowledge_doc table in PostgreSQL."""

    def __init__(self, settings: Settings, chat_model=None):
        self.settings = settings
        self.chat_model = chat_model
        self._lock = threading.Lock()
        self._docs: dict[str, dict] = {}
        self._plain: dict[str, Document] = {}
        self._indexed: set[str] = set()
        self._store = None
        self._engine = app_engine(settings.postgres_uri)
        _open_catalog(self._engine)
        self._load_catalog()

    def provider_summary(self) -> str:
        if _persistent(self.settings):
            return "postgres (pgvector)"
        return "in-memory (langgraph-embedding)"

    def list_documents(self) -> list[dict]:
        with self._lock:
            rows = [self._view(doc) for doc in self._docs.values()]
        rows.sort(key=lambda item: item["createdAt"], reverse=True)
        return rows

    def delete_document(self, doc_id: str) -> bool:
        if not doc_id or not str(doc_id).strip():
            return False
        with self._lock:
            doc = self._docs.get(doc_id)
            if doc is None:
                return False
            ids = list(doc["chunkIds"])
        try:
            self._drop(ids, doc_id)
        except Exception as ex:
            raise BusinessError("向量删除失败") from ex
        with self._lock:
            current = self._docs.pop(doc_id, None)
            if current is None:
                return False
            for chunk_id in current["chunkIds"]:
                self._plain.pop(chunk_id, None)
                self._indexed.discard(chunk_id)
            self._forget_doc(doc_id)
        return True

    def add_document(self, title: str, category: str, source: str, chunks: list[str], doc_id: str | None = None) -> dict | None:
        texts = [chunk.strip() for chunk in chunks if chunk and chunk.strip()]
        if not texts:
            return None
        if doc_id:
            self.delete_document(doc_id)
        doc = {
            "id": doc_id or str(uuid.uuid4()),
            "title": (title or "").strip() or "未命名资料",
            "category": category or "guide",
            "source": source or "manual",
            "createdAt": _millis(),
            "preview": "",
            "chunkIds": [],
            "chunks": texts,
        }
        documents = []
        for text in texts:
            chunk_id = str(uuid.uuid4())
            doc["chunkIds"].append(chunk_id)
            if not doc["preview"]:
                doc["preview"] = text[:80]
            documents.append(Document(
                id=chunk_id,
                page_content=text,
                metadata={"docId": doc["id"], "title": doc["title"], "source": doc["source"]},
            ))
        with self._lock:
            self._docs[doc["id"]] = doc
            for item in documents:
                self._plain[item.id] = item
            self._save_doc(doc)
            view = self._view(doc)
        if not self._index(documents):
            with self._lock:
                for item in documents:
                    self._indexed.discard(item.id)
        return view

    def search_hits(self, question: str, top_k: int) -> list[dict]:
        if question is None or not str(question).strip():
            return []
        limit = max(1, top_k)
        self._cover_plain()
        if self._covered() or _persistent(self.settings):
            found = self._search_store(question, limit)
            if found:
                return found
        with self._lock:
            plain = list(self._plain.values())
        return [_hit(item, 0) for item in plain[:limit]]

    def search_texts(self, question: str, top_k: int) -> list[str]:
        return [hit["text"] for hit in self.search_hits(question, top_k) if hit.get("text")]

    def ingest(self, body: dict) -> int:
        docs = _documents(body)
        if not docs:
            raise BusinessError("没有可入库的内容")
        stored = self.add_document(_document_title(body, docs[0]), _category(body), "manual", docs)
        if stored is None:
            raise BusinessError("没有可入库的内容")
        return len(docs)

    def ask(self, question: str, top_k: int | None) -> dict:
        limit = self.settings.top_k if top_k is None or top_k <= 0 else top_k
        hits = self.search_hits(question, limit)
        if not hits:
            return {"answer": "知识库暂无可匹配内容。可以先写入资料。", "references": []}
        context = []
        for index, hit in enumerate(hits, start=1):
            title = hit.get("title") or ""
            head = f"[{index}] " + (title + "\n" if title else "")
            context.append(head + (hit.get("text") or "") + "\n---\n")
        prompt = (
            "你是制造业设备点检与运维专家。只根据下面的知识片段回答，步骤要能在现场执行。知识不够时直接说明，不要编造案例。\n\n问题："
            + question + "\n\n知识片段：\n" + "".join(context)
        )
        answer = ""
        if self.chat_model is not None:
            try:
                response = self.chat_model.invoke([HumanMessage(content=prompt)])
                answer = getattr(response, "content", "") or ""
                if not isinstance(answer, str):
                    answer = str(answer)
            except Exception:
                answer = "模型暂不可用，请先查看命中的知识片段。"
        return {"answer": answer, "references": hits}

    def _view(self, doc: dict) -> dict:
        return {
            "id": doc["id"],
            "title": doc["title"],
            "category": doc["category"],
            "source": doc["source"],
            "chunkCount": len(doc["chunkIds"]),
            "createdAt": doc["createdAt"],
            "preview": doc["preview"],
        }

    def _embeddings(self):
        embedder = getattr(self, "_embedder", None)
        if embedder is not None:
            return embedder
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

    def _embed_or_none(self, text: str):
        if not text or not text.strip():
            return None
        try:
            return [float(item) for item in self._embeddings().embed_query(text)]
        except Exception:
            return None

    def _vector_store(self):
        if self._store is not None:
            return self._store
        embeddings = self._embeddings()
        if _persistent(self.settings):
            store = PgChunkStore(self._engine, embeddings)
        else:
            store = InMemoryVectorStore(embeddings)
        self._store = store
        return store

    def _index(self, documents: list[Document]) -> bool:
        if not documents:
            return True
        try:
            self._vector_store().add_documents(documents)
        except Exception:
            return False
        self._indexed.update(item.id for item in documents if item.id)
        return True

    def _covered(self) -> bool:
        with self._lock:
            return bool(self._plain) and set(self._plain) <= self._indexed

    def _cover_plain(self) -> None:
        # shortcut: memory vectors are rebuilt on the next search; pgvector rows stay. Re-embed at startup if the first search must not wait.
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
            except json.JSONDecodeError:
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
            }
            self._docs[doc["id"]] = doc
            for chunk_id, chunk in zip(doc["chunkIds"], doc["chunks"]):
                self._plain[chunk_id] = Document(
                    id=chunk_id,
                    page_content=chunk,
                    metadata={"docId": doc["id"], "title": doc["title"], "source": doc["source"]},
                )

    def _save_doc(self, doc: dict) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO knowledge_doc (doc_id, title, category, source, created_at, preview, chunk_ids, chunks)
                    VALUES (:doc_id, :title, :category, :source, :created_at, :preview, :chunk_ids, :chunks)
                    ON CONFLICT(doc_id) DO UPDATE SET
                        title = excluded.title,
                        category = excluded.category,
                        source = excluded.source,
                        created_at = excluded.created_at,
                        preview = excluded.preview,
                        chunk_ids = excluded.chunk_ids,
                        chunks = excluded.chunks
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
                },
            )

    def _forget_doc(self, doc_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(text("DELETE FROM knowledge_doc WHERE doc_id = :doc_id"), {"doc_id": doc_id})

    def _search_store(self, question: str, limit: int) -> list[dict]:
        try:
            pairs = self._vector_store().similarity_search_with_score(question, k=limit)
        except Exception:
            return []
        hits = []
        for doc, score in pairs:
            if not doc.page_content:
                continue
            hits.append(_hit(doc, float(score or 0)))
        return hits

    def _drop(self, ids: list[str], doc_id: str | None = None) -> None:
        store = self._vector_store()
        if _persistent(self.settings) and doc_id:
            store.delete_doc(doc_id)
            return
        if ids:
            store.delete(ids)


def _open_catalog(engine) -> None:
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
                chunks TEXT NOT NULL
            )
            """
        ))


def _persistent(settings: Settings) -> bool:
    return settings.vector_provider != "memory"


class PgChunkStore:
    def __init__(self, engine, embeddings):
        self.engine = engine
        self.embeddings = embeddings
        _open_vectors(engine)

    def add_documents(self, documents: list[Document]) -> None:
        vectors = self.embeddings.embed_documents([doc.page_content for doc in documents])
        if len(vectors) != len(documents):
            raise RuntimeError("embedding count mismatch")
        with self.engine.begin() as conn:
            for doc, vector in zip(documents, vectors):
                values = [float(item) for item in vector]
                if not doc.id or not values:
                    raise RuntimeError("missing embedding")
                meta = doc.metadata or {}
                conn.execute(
                    text(
                        """
                        INSERT INTO knowledge_chunk (chunk_id, doc_id, title, source, content, embedding)
                        VALUES (:chunk_id, :doc_id, :title, :source, :content, CAST(:embedding AS vector))
                        ON CONFLICT (chunk_id) DO UPDATE SET
                            doc_id = excluded.doc_id,
                            title = excluded.title,
                            source = excluded.source,
                            content = excluded.content,
                            embedding = excluded.embedding
                        """
                    ),
                    {
                        "chunk_id": doc.id,
                        "doc_id": str(meta.get("docId") or ""),
                        "title": str(meta.get("title") or ""),
                        "source": str(meta.get("source") or ""),
                        "content": doc.page_content or "",
                        "embedding": _vector_literal(values),
                    },
                )

    def similarity_search_with_score(self, question: str, k: int = 4):
        vector = [float(item) for item in self.embeddings.embed_query(question)]
        if not vector:
            return []
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT content, doc_id, title, source,
                           1 - (embedding <=> CAST(:embedding AS vector)) AS score
                    FROM knowledge_chunk
                    ORDER BY embedding <=> CAST(:embedding AS vector)
                    LIMIT :k
                    """
                ),
                {"embedding": _vector_literal(vector), "k": k},
            ).mappings().all()
        found = []
        for row in rows:
            found.append((
                Document(
                    page_content=row["content"] or "",
                    metadata={"docId": row["doc_id"], "title": row["title"], "source": row["source"]},
                ),
                float(row["score"] or 0),
            ))
        return found

    def delete_doc(self, doc_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM knowledge_chunk WHERE doc_id = :doc_id"), {"doc_id": doc_id})

    def delete(self, ids: list[str] | None = None) -> None:
        if not ids:
            return
        with self.engine.begin() as conn:
            for chunk_id in ids:
                conn.execute(
                    text("DELETE FROM knowledge_chunk WHERE chunk_id = :chunk_id"),
                    {"chunk_id": chunk_id},
                )


def _open_vectors(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        # shortcut: exact scan, no HNSW; add an index when knowledge_chunk passes a few thousand rows
        conn.execute(text(
            """
            CREATE TABLE IF NOT EXISTS knowledge_chunk (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                content TEXT NOT NULL,
                embedding vector NOT NULL
            )
            """
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS knowledge_chunk_doc ON knowledge_chunk (doc_id)"
        ))


def _vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{item:.8g}" for item in values) + "]"


def _hit(doc: Document, score: float) -> dict:
    metadata = doc.metadata or {}
    return {
        "docId": metadata.get("docId"),
        "title": metadata.get("title"),
        "text": doc.page_content or "",
        "score": score,
    }


def _millis() -> int:
    return int(time.time() * 1000)


def _documents(body: dict | None) -> list[str]:
    if not body:
        return []
    kind = str(body.get("knowledgeType") or "unstructured").strip().lower()
    if kind == "structured":
        return _structured(body.get("sourceName"), body.get("structuredContent"))
    return _unstructured(body.get("sourceName"), body.get("textContent"))


def _structured(source_name, content) -> list[str]:
    if content is None or not str(content).strip():
        return []
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as ex:
        raise BusinessError("结构化知识解析失败，请确认是合法JSON对象或JSON数组") from ex
    rows = parsed if isinstance(parsed, list) else [parsed]
    docs = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        lines = [f"来源: {source_name or 'structured'}"]
        lines.extend(f"{key}: {value}" for key, value in row.items())
        docs.append("\n".join(lines))
    return docs


def _unstructured(source_name, content) -> list[str]:
    if content is None or not str(content).strip():
        return []
    docs = []
    index = 1
    for chunk in re.split(r"\n\s*\n", str(content)):
        bit = chunk.strip()
        if not bit:
            continue
        docs.append(f"来源: {source_name or 'unstructured'}\n段落序号: {index}\n{bit}")
        index += 1
    return docs


def _category(body: dict) -> str:
    category = str(body.get("category") or "").strip().lower()
    return category if category in CATEGORIES else "guide"


def _document_title(body: dict, first: str) -> str:
    source = str(body.get("sourceName") or "").strip()
    if source:
        return source[:80]
    for line in first.splitlines():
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
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except BusinessError:
        raise
    except FileNotDecryptedError as ex:
        raise BusinessError("PDF 有密码，无法读取") from ex
    except Exception as ex:
        message = str(ex).lower()
        if "password" in message or "decrypt" in message:
            raise BusinessError("PDF 有密码，无法读取") from ex
        raise BusinessError("文件无法读取，请确认是有效的 PDF") from ex
