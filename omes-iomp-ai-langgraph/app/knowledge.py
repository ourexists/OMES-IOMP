import io
import json
import math
import re
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import unescape

import httpx
from langchain_core.messages import HumanMessage

from app.config import Settings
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
    else:
        raise BusinessError("只支持 txt、md、csv、json、docx、pdf")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise BusinessError("文件里没有可入库的文字")
    return text


class KnowledgeBase:
    """shortcut: document list lives in this process, same as the Java service; persist when the index must survive restart."""

    def __init__(self, settings: Settings, chat_model=None):
        self.settings = settings
        self.chat_model = chat_model
        self._lock = threading.Lock()
        self._docs: dict[str, dict] = {}
        self._chunks: dict[str, dict] = {}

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
            doc = self._docs.pop(doc_id, None)
            if doc is None:
                return False
            for chunk_id in doc["chunkIds"]:
                self._chunks.pop(chunk_id, None)
        self._delete_qdrant({"must": [_match("docId", doc_id)]})
        return True

    def add_document(self, title: str, category: str, source: str, chunks: list[str]) -> dict | None:
        texts = [chunk.strip() for chunk in chunks if chunk and chunk.strip()]
        if not texts:
            return None
        doc = {
            "id": str(uuid.uuid4()),
            "title": (title or "").strip() or "未命名资料",
            "category": category or "guide",
            "source": source or "manual",
            "createdAt": _millis(),
            "preview": "",
            "chunkIds": [],
        }
        points = []
        with self._lock:
            for text in texts:
                chunk_id = str(uuid.uuid4())
                vector = self._embed_or_none(text)
                self._chunks[chunk_id] = {"text": text, "vector": vector, "docId": doc["id"], "title": doc["title"]}
                doc["chunkIds"].append(chunk_id)
                if not doc["preview"]:
                    doc["preview"] = text[:80]
                if vector:
                    points.append({
                        "id": chunk_id,
                        "vector": vector,
                        "payload": {"text": text, "docId": doc["id"], "title": doc["title"], "source": doc["source"]},
                    })
            self._docs[doc["id"]] = doc
            view = self._view(doc)
        if points:
            self._upsert_qdrant(points)
        return view

    def clear_inspection(self) -> None:
        with self._lock:
            ids = [doc["id"] for doc in self._docs.values() if doc["source"] == "inspection"]
            for doc_id in ids:
                doc = self._docs.pop(doc_id)
                for chunk_id in doc["chunkIds"]:
                    self._chunks.pop(chunk_id, None)
        self._delete_qdrant({"must": [_match("source", "inspection")]})

    def search_hits(self, question: str, top_k: int) -> list[dict]:
        if question is None or not str(question).strip():
            return []
        limit = max(1, top_k)
        vector = self._embed_or_none(question)
        if self.settings.vector_provider == "qdrant" and vector:
            found = self._search_qdrant(vector, limit)
            if found:
                return found
        with self._lock:
            chunks = list(self._chunks.items())
        if not chunks:
            return []
        if vector is None:
            return [_hit(chunk_id, chunk, 0) for chunk_id, chunk in chunks[:limit]]
        scored = []
        for chunk_id, chunk in chunks:
            if chunk.get("vector"):
                scored.append(( _cosine(vector, chunk["vector"]), chunk_id, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        hits = [_hit(chunk_id, chunk, score) for score, chunk_id, chunk in scored[:limit]]
        if hits:
            return hits
        return [_hit(chunk_id, chunk, 0) for chunk_id, chunk in chunks[:limit]]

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
        size = 50 if limit is None or limit <= 0 else limit
        end = datetime.now(timezone(timedelta(hours=8)))
        start = end - timedelta(days=7)
        body = {"page": 1, "pageSize": size, "recordTimeStart": start.strftime("%Y-%m-%d %H:%M:%S")}
        response = client.post("/inspection/record/selectByPage", body)
        from app.portal import data_of
        records = data_of(response) or []
        if not isinstance(records, list):
            records = []
        self.clear_inspection()
        indexed = 0
        for record in records:
            text = _record_text(record)
            if not text.strip():
                continue
            self.add_document(_record_title(record), "inspection", "inspection", [text])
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

    def _embed_or_none(self, text: str):
        if not text or not text.strip():
            return None
        url = self.settings.base_url.rstrip("/") + "/embeddings"
        headers = {"Authorization": f"Bearer {self.settings.api_key}", "Content-Type": "application/json"}
        try:
            response = httpx.post(
                url,
                headers=headers,
                json={"model": self.settings.embed_model, "input": text},
                timeout=30,
            )
            response.raise_for_status()
            vector = response.json()["data"][0]["embedding"]
            return [float(item) for item in vector]
        except Exception:
            return None

    def _upsert_qdrant(self, points: list[dict]) -> None:
        if self.settings.vector_provider != "qdrant" or not points:
            return
        dim = len(points[0]["vector"])
        base = self.settings.qdrant_url.rstrip("/")
        name = self.settings.qdrant_collection
        headers = {"Content-Type": "application/json"}
        if self.settings.qdrant_api_key:
            headers["api-key"] = self.settings.qdrant_api_key
        try:
            httpx.put(
                f"{base}/collections/{name}",
                headers=headers,
                json={"vectors": {"size": dim, "distance": "Cosine"}},
                timeout=5,
            )
            httpx.put(
                f"{base}/collections/{name}/points",
                headers=headers,
                json={"points": points},
                timeout=10,
            )
        except Exception:
            return

    def _search_qdrant(self, vector: list[float], limit: int) -> list[dict]:
        base = self.settings.qdrant_url.rstrip("/")
        name = self.settings.qdrant_collection
        headers = {"Content-Type": "application/json"}
        if self.settings.qdrant_api_key:
            headers["api-key"] = self.settings.qdrant_api_key
        try:
            response = httpx.post(
                f"{base}/collections/{name}/points/search",
                headers=headers,
                json={"vector": vector, "limit": limit, "with_payload": True},
                timeout=5,
            )
            response.raise_for_status()
            hits = []
            for point in response.json().get("result") or []:
                payload = point.get("payload") or {}
                text = payload.get("text") or ""
                if not text:
                    continue
                hits.append({
                    "docId": payload.get("docId"),
                    "title": payload.get("title"),
                    "text": text,
                    "score": point.get("score") or 0,
                })
            return hits
        except Exception:
            return []

    def _delete_qdrant(self, filt: dict) -> None:
        if self.settings.vector_provider != "qdrant":
            return
        base = self.settings.qdrant_url.rstrip("/")
        name = self.settings.qdrant_collection
        headers = {"Content-Type": "application/json"}
        if self.settings.qdrant_api_key:
            headers["api-key"] = self.settings.qdrant_api_key
        try:
            httpx.post(
                f"{base}/collections/{name}/points/delete",
                headers=headers,
                json={"filter": filt},
                timeout=5,
            )
        except Exception:
            return


def _hit(chunk_id: str, chunk: dict, score: float) -> dict:
    return {"docId": chunk.get("docId"), "title": chunk.get("title"), "text": chunk.get("text") or "", "score": score}


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _match(key: str, value: str) -> dict:
    return {"key": key, "match": {"value": value}}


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
