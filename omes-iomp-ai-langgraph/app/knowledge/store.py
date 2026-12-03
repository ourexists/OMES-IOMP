import io
import json
import re
import sqlite3
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import unescape

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
from langchain_core.vectorstores import InMemoryVectorStore

from app.config import Settings, ollama_host
from app.errors import BusinessError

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
    """Document list is the knowledge_doc table in the session sqlite."""

    def __init__(self, settings: Settings, chat_model=None):
        self.settings = settings
        self.chat_model = chat_model
        self._lock = threading.Lock()
        self._docs: dict[str, dict] = {}
        self._plain: dict[str, Document] = {}
        self._indexed: set[str] = set()
        self._store = None
        self._db = _open_catalog(settings.session_db)
        self._load_catalog()

    def provider_summary(self) -> str:
        if self.settings.vector_provider == "qdrant":
            return "qdrant (langgraph + openai-embedding)"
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

    def clear_inspection(self) -> None:
        with self._lock:
            ids = [doc["id"] for doc in self._docs.values() if doc["source"] == "inspection"]
            chunk_ids = []
            for doc_id in ids:
                doc = self._docs.pop(doc_id)
                chunk_ids.extend(doc["chunkIds"])
                for chunk_id in doc["chunkIds"]:
                    self._plain.pop(chunk_id, None)
                    self._indexed.discard(chunk_id)
                self._forget_doc(doc_id)
        self._drop(chunk_ids)
        if self.settings.vector_provider == "qdrant":
            self._drop_qdrant_source("inspection")

    def search_hits(self, question: str, top_k: int) -> list[dict]:
        if question is None or not str(question).strip():
            return []
        limit = max(1, top_k)
        self._cover_plain()
        if self._covered() or self.settings.vector_provider == "qdrant":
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

    def reindex(self, client, limit: int | None) -> int:
        size = 50 if limit is None or limit <= 0 else min(int(limit), 50)
        end = datetime.now(timezone(timedelta(hours=8)))
        start = end - timedelta(days=7)
        body = {"page": 1, "pageSize": size, "recordTimeStart": start.strftime("%Y-%m-%d %H:%M:%S")}
        response = client.post("/inspection/record/selectByPage", body)
        from app.portal import data_of
        records = data_of(response) or []
        if not isinstance(records, list):
            records = []
        indexed = 0
        for record in records:
            text = _record_text(record)
            if not text.strip():
                continue
            record_id = str(record.get("id") or "").strip() if isinstance(record, dict) else ""
            doc_id = f"inspection:{record_id}" if record_id else None
            if self.add_document(_record_title(record), "inspection", "inspection", [text], doc_id) is not None:
                indexed += 1
        return indexed

    def ask(self, question: str, top_k: int | None) -> dict:
        limit = self.settings.top_k if top_k is None or top_k <= 0 else top_k
        hits = self.search_hits(question, limit)
        if not hits:
            return {"answer": "知识库暂无可匹配内容。可以先写入资料，或从巡检记录同步。", "references": []}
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
        if self.settings.vector_provider == "qdrant":
            store = _qdrant_store(self.settings, embeddings)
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
        # shortcut: memory vectors are rebuilt on the next search; qdrant points stay. Re-embed at startup if the first search must not wait.
        if self.settings.vector_provider == "qdrant":
            return
        with self._lock:
            missing = [item for item in self._plain.values() if item.id not in self._indexed]
        if missing:
            self._index(missing)

    def _load_catalog(self) -> None:
        rows = self._db.execute("SELECT * FROM knowledge_doc").fetchall()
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
            for chunk_id, text in zip(doc["chunkIds"], doc["chunks"]):
                self._plain[chunk_id] = Document(
                    id=chunk_id,
                    page_content=text,
                    metadata={"docId": doc["id"], "title": doc["title"], "source": doc["source"]},
                )

    def _save_doc(self, doc: dict) -> None:
        self._db.execute(
            """
            INSERT INTO knowledge_doc (doc_id, title, category, source, created_at, preview, chunk_ids, chunks)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                title = excluded.title,
                category = excluded.category,
                source = excluded.source,
                created_at = excluded.created_at,
                preview = excluded.preview,
                chunk_ids = excluded.chunk_ids,
                chunks = excluded.chunks
            """,
            (
                doc["id"], doc["title"], doc["category"], doc["source"], doc["createdAt"], doc["preview"],
                json.dumps(doc["chunkIds"], ensure_ascii=False), json.dumps(doc["chunks"], ensure_ascii=False),
            ),
        )
        self._db.commit()

    def _forget_doc(self, doc_id: str) -> None:
        self._db.execute("DELETE FROM knowledge_doc WHERE doc_id = ?", (doc_id,))
        self._db.commit()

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
        if self.settings.vector_provider == "qdrant" and doc_id:
            from qdrant_client import models

            store.client.delete(
                collection_name=store.collection_name,
                points_selector=models.Filter(must=[
                    models.FieldCondition(key="metadata.docId", match=models.MatchValue(value=doc_id)),
                ]),
            )
            return
        if ids:
            store.delete(ids)

    def _drop_qdrant_source(self, source: str) -> None:
        # shortcut: points written before the LangChain store kept source at the top level, re-ingest to read them
        try:
            store = self._vector_store()
            from qdrant_client import models

            store.client.delete(
                collection_name=store.collection_name,
                points_selector=models.Filter(should=[
                    models.FieldCondition(key="metadata.source", match=models.MatchValue(value=source)),
                    models.FieldCondition(key="source", match=models.MatchValue(value=source)),
                ]),
            )
        except Exception:
            return


def _open_catalog(path):
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(file, check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_doc (
            doc_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            source TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            preview TEXT NOT NULL,
            chunk_ids TEXT NOT NULL,
            chunks TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _qdrant_store(settings: Settings, embeddings):
    from langchain_qdrant import QdrantVectorStore

    return QdrantVectorStore.construct_instance(
        embedding=embeddings,
        client_options={
            "url": settings.qdrant_url,
            "api_key": settings.qdrant_api_key or None,
            "timeout": 5,
            "check_compatibility": False,
        },
        collection_name=settings.qdrant_collection,
    )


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


def _record_title(record: dict) -> str:
    name = str(record.get("equipName") or "").strip()
    code = str(record.get("equipSelfCode") or "").strip()
    if name and code:
        title = f"{name} {code}"
    else:
        title = name or code or "巡检记录"
    return title[:80]


def _record_text(record) -> str:
    if not isinstance(record, dict):
        return ""
    lines = [
        f"设备: {_record_title(record)}",
        f"巡检时间: {record.get('recordTime') or '-'}",
        f"分值: {'-' if record.get('score') is None else record.get('score')}",
    ]
    for item in record.get("items") or []:
        if not isinstance(item, dict):
            continue
        lines.append(
            f"- 项目: {item.get('itemName')}, 结果: {item.get('resultDesc')}, 备注: {item.get('remark')}"
        )
    return "\n".join(lines)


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
