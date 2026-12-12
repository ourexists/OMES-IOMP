import io
import json
import uuid
import zipfile

from langchain_core.messages import AIMessage, HumanMessage
from fastapi.testclient import TestClient

from app.chat import ChatService
from app.config import Settings
from app.context import pop, push
from app.agents import Outcome
from app.knowledge import KnowledgeBase
from app.main import create_app
from app.chat.sessions import SessionStore


class FakeOrchestrator:
    def agent_ids(self):
        return ["device-agent", "knowledge-agent"]

    def run(self, messages):
        return Outcome("device-agent", "先看数量", "在线 3 台")

    def events(self, messages, selected=None):
        agent = selected or "device-agent"
        yield ("thought", "先看数量")
        yield ("answer", "在线 3 台")
        yield ("outcome", Outcome(agent, "先看数量", "在线 3 台"))


def _app(ai_settings):
    settings = ai_settings(internal_key="test-key")
    sessions = SessionStore(settings.ai_postgres_uri)
    knowledge = KnowledgeBase(settings)
    chat = ChatService(settings, sessions, FakeOrchestrator())
    return create_app(settings, chat, knowledge), knowledge


def test_openapi_lists_application_routes(ai_settings):
    app, _knowledge = _app(ai_settings)
    spec = TestClient(app).get("/openapi.json").json()
    paths = spec["paths"]
    assert paths["/inspection/ai/agent/multi-chat"]["post"]["summary"] == "多Agent对话（含自定义子Agent）"
    assert paths["/inspection/ai/agent/multi-chat/stream"]["post"]["summary"] == "多Agent对话流式输出（SSE）"
    assert paths["/inspection/ai/knowledge/ask"]["post"]["tags"] == ["AI巡检报告-知识库子模块"]
    chat_schema = spec["components"]["schemas"]["ChatRequest"]["properties"]
    assert "message" in chat_schema and "sessionId" in chat_schema


def test_chat_session_and_stream(ai_settings):
    app, _knowledge = _app(ai_settings)
    client = TestClient(app)
    denied = client.get("/inspection/ai/agent/multi-chat/config")
    assert denied.status_code == 200
    assert denied.json()["code"] == 405

    headers = {"x-omes-internal-key": "test-key"}
    created = client.post("/inspection/ai/agent/multi-chat/session/create", headers=headers, json={})
    assert created.json()["msg"] == "请先登录"
    named = headers | {"x-route-era-user": json.dumps({"userInfo": {"username": "bob"}})}
    assert client.post("/inspection/ai/agent/multi-chat/session/create", headers=named, json={}).json()["msg"] == "请先登录"
    assert client.get("/inspection/ai/agent/multi-chat/session/list", headers=headers).json()["msg"] == "请先登录"
    config = client.get("/inspection/ai/agent/multi-chat/config", headers=headers)
    assert "device-agent" in config.json()["data"]["enabledAgents"]

    user = headers | {"x-route-era-user": json.dumps({"userInfo": {"id": "u1"}})}
    other = headers | {"x-route-era-user": json.dumps({"userInfo": {"id": "u2"}})}
    reply = client.post(
        "/inspection/ai/agent/multi-chat",
        headers=user,
        json={"message": "现在有几台设备在线？请统计全部设备不要把这句话当设备名"},
    )
    body = reply.json()
    assert body["code"] == 200
    assert body["data"]["finalAnswer"] == "在线 3 台"
    assert body["data"]["usedAgents"] == ["device-agent"]
    session_id = body["data"]["sessionId"]
    listed = client.get("/inspection/ai/agent/multi-chat/session/list", headers=user).json()["data"]
    assert listed[0]["title"].startswith("现在有几台设备在线")
    assert client.get("/inspection/ai/agent/multi-chat/session/list", headers=other).json()["data"] == []
    stolen = client.post(
        "/inspection/ai/agent/multi-chat",
        headers=other,
        json={"message": "再问一次", "sessionId": session_id},
    )
    assert stolen.json()["msg"] == "无权访问该会话"

    with client.stream(
        "POST",
        "/inspection/ai/agent/multi-chat/stream",
        headers=user,
        json={"message": "再看一次在线数", "sessionId": session_id},
    ) as response:
        raw = "".join(response.iter_text())
    assert "event:answer" in raw
    assert "在线 3 台" in raw
    assert "event:done" in raw
    messages = client.get(
        "/inspection/ai/agent/multi-chat/session/messages",
        headers=user,
        params={"sessionId": session_id},
    ).json()["data"]
    assert [item["role"] for item in messages].count("assistant-final") == 2
    client.post(
        "/inspection/ai/agent/multi-chat/session/delete",
        headers=user,
        params={"sessionId": session_id},
    )


def test_copilot_runtime_uses_the_same_session(ai_settings):
    app, _knowledge = _app(ai_settings)
    client = TestClient(app)
    headers = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u1"}})}
    info = client.get("/inspection/ai/copilotkit/info", headers=headers)
    assert info.status_code == 200
    agents = info.json()["agents"]
    assert "default" in agents
    assert "device-agent" in agents
    assert info.json()["mode"] == "sse"
    missing = client.post("/inspection/ai/copilotkit/agent/missing/run", headers=headers, json={})
    assert missing.status_code == 404

    thread_id = str(uuid.uuid4())
    with client.stream(
        "POST",
        "/inspection/ai/copilotkit/agent/device-agent/run",
        headers=headers,
        json={
            "threadId": thread_id,
            "runId": "run-1",
            "messages": [{"id": "m1", "role": "user", "content": "现在有几台设备在线"}],
        },
    ) as response:
        raw = "".join(response.iter_text())
    assert "TEXT_MESSAGE_CONTENT" in raw
    assert "在线 3 台" in raw
    assert "REASONING_MESSAGE_CONTENT" in raw
    assert "RUN_FINISHED" in raw
    listed = client.get("/inspection/ai/copilotkit/threads", headers=headers).json()["threads"]
    assert listed[0]["id"] == thread_id
    assert listed[0]["name"].startswith("现在有几台设备在线")
    replay = client.post(
        "/inspection/ai/copilotkit/agent/default/connect",
        headers=headers,
        json={"threadId": thread_id},
    )
    assert "MESSAGES_SNAPSHOT" in replay.text
    assert "在线 3 台" in replay.text
    assert "先看数量" in replay.text
    assert "cancelled" not in raw
    other = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u2"}})}
    hidden = client.post(
        "/inspection/ai/copilotkit/agent/default/connect",
        headers=other,
        json={"threadId": thread_id},
    )
    assert "在线 3 台" not in hidden.text
    stopped = client.post(
        "/inspection/ai/copilotkit/agent/default/stop/" + thread_id,
        headers=headers,
    )
    assert stopped.json()["stopped"] is True
    stranger = client.delete("/inspection/ai/copilotkit/threads/" + thread_id, headers=other)
    assert stranger.status_code == 204
    assert client.get("/inspection/ai/copilotkit/threads", headers=headers).json()["threads"]
    removed = client.delete("/inspection/ai/copilotkit/threads/" + thread_id, headers=headers)
    assert removed.status_code == 204
    assert client.get("/inspection/ai/copilotkit/threads", headers=headers).json()["threads"] == []


def test_copilot_rename_archive_and_regenerate(ai_settings):
    app, _knowledge = _app(ai_settings)
    client = TestClient(app)
    headers = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u1"}})}
    other = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u2"}})}
    thread_id = str(uuid.uuid4())
    payload = {
        "threadId": thread_id,
        "runId": "run-1",
        "messages": [{"id": "m1", "role": "user", "content": "现在有几台设备在线"}],
    }
    with client.stream("POST", "/inspection/ai/copilotkit/agent/default/run", headers=headers, json=payload) as response:
        assert "在线 3 台" in "".join(response.iter_text())

    again = {**payload, "runId": "run-2", "forwardedProps": {"regenerate": True}}
    with client.stream("POST", "/inspection/ai/copilotkit/agent/default/run", headers=headers, json=again) as response:
        assert "在线 3 台" in "".join(response.iter_text())
    messages = client.get(
        "/inspection/ai/agent/multi-chat/session/messages",
        headers=headers,
        params={"sessionId": thread_id},
    ).json()["data"]
    roles = [item["role"] for item in messages]
    assert roles.count("user") == 1
    assert roles.count("assistant-final") == 1
    assert roles.count("assistant-thought") == 1

    denied = client.patch(
        "/inspection/ai/copilotkit/threads/" + thread_id,
        headers=other,
        json={"agentId": "default", "name": "别人改的"},
    )
    assert denied.status_code == 404
    renamed = client.patch(
        "/inspection/ai/copilotkit/threads/" + thread_id,
        headers=headers,
        json={"agentId": "default", "name": "在线设备"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "在线设备"
    listed = client.get("/inspection/ai/copilotkit/threads", headers=headers, params={"agentId": "default"}).json()["threads"]
    assert listed[0]["name"] == "在线设备"
    assert listed[0]["archived"] is False

    stranger = client.post(
        "/inspection/ai/copilotkit/threads/" + thread_id + "/archive",
        headers=other,
        json={"agentId": "default"},
    )
    assert stranger.status_code == 404
    archived = client.post(
        "/inspection/ai/copilotkit/threads/" + thread_id + "/archive",
        headers=headers,
        json={"agentId": "default"},
    )
    assert archived.status_code == 204
    assert client.get("/inspection/ai/copilotkit/threads", headers=headers).json()["threads"] == []
    assert client.get("/inspection/ai/agent/multi-chat/session/list", headers=headers).json()["data"] == []
    hidden = client.get(
        "/inspection/ai/copilotkit/threads",
        headers=headers,
        params={"includeArchived": "true", "agentId": "default"},
    ).json()["threads"]
    assert hidden[0]["id"] == thread_id
    assert hidden[0]["archived"] is True
    restored = client.patch(
        "/inspection/ai/copilotkit/threads/" + thread_id,
        headers=headers,
        json={"agentId": "default", "archived": False},
    )
    assert restored.status_code == 200
    active = client.get("/inspection/ai/copilotkit/threads", headers=headers).json()["threads"]
    assert active[0]["id"] == thread_id
    assert active[0]["name"] == "在线设备"
    assert active[0]["archived"] is False
    assert client.get(
        "/inspection/ai/copilotkit/threads",
        headers=headers,
        params={"agentId": "device-agent"},
    ).json()["threads"] == []


def test_copilot_stop_cancels_before_the_answer_is_saved():
    from app.chat.copilot import _request_stop, _run

    saved = {}

    class PausingChat:
        class sessions:
            @staticmethod
            def ensure_session(thread_id, title, operator):
                return None

        def iterate(self, body, selected=None):
            yield ("status", "thinking")
            yield ("thought", "先看数量")
            _request_stop(body["sessionId"])
            saved["reached"] = True
            yield ("answer", "在线 3 台")
            yield ("final", {"finalAnswer": "在线 3 台"})

        def messages(self, session_id):
            return []

    tokens = push({}, "u1")
    try:
        raw = "".join(_run(PausingChat(), "default", {
            "threadId": "thread-stop",
            "messages": [{"role": "user", "content": "现在有几台设备在线"}],
        }))
    finally:
        pop(tokens)
    assert "REASONING_MESSAGE_START" in raw
    assert "先看数量" in raw
    assert "在线 3 台" not in raw
    assert '"type": "cancelled"' in raw
    assert saved.get("reached") is True


def test_knowledge_ingest_and_extract(ai_settings):
    from tests.test_knowledge_store import AxisEmbeddings

    app, knowledge = _app(ai_settings)
    knowledge._embedder = AxisEmbeddings()
    client = TestClient(app)
    bare = {"x-omes-internal-key": "test-key"}
    headers = bare | {"x-route-era-user": json.dumps({
        "userInfo": {"id": "u1"},
        "tenantInfoMap": {"t1": {"tenantId": "t1"}},
    })}
    denied = client.post(
        "/inspection/ai/knowledge/ingest",
        headers=bare,
        json={"knowledgeType": "unstructured", "sourceName": "点检手册", "textContent": "先断电"},
    )
    assert denied.json()["msg"] == "请先登录"
    assert client.get("/inspection/ai/knowledge/documents", headers=bare).json()["msg"] == "请先登录"
    assert client.post(
        "/inspection/ai/knowledge/documents/delete",
        headers=bare,
        params={"docId": "missing"},
    ).json()["msg"] == "请先登录"
    assert client.post(
        "/inspection/ai/knowledge/ask",
        headers=bare,
        json={"question": "怎么点检"},
    ).json()["msg"] == "请先登录"
    assert client.post(
        "/inspection/ai/knowledge/extract",
        headers=bare,
        files={"file": ("a.txt", b"hello", "text/plain")},
    ).json()["msg"] == "请先登录"
    saved = client.post(
        "/inspection/ai/knowledge/ingest",
        headers=headers,
        json={"knowledgeType": "unstructured", "sourceName": "点检手册", "textContent": "先断电\n\n再挂牌"},
    )
    assert saved.json()["data"]["ingested"] == 2
    docs = client.get("/inspection/ai/knowledge/documents", headers=headers).json()["data"]["documents"]
    assert docs[0]["title"] == "点检手册"
    assert docs[0]["status"] == "published"
    assert docs[0]["version"] == 1
    assert docs[0]["visibility"] == "tenant"
    answer = client.post(
        "/inspection/ai/knowledge/ask",
        headers=headers,
        json={"question": "怎么点检"},
    ).json()["data"]
    assert answer["abstained"] is False
    assert answer["references"]
    assert answer["references"][0]["chunkId"]
    assert "断电" in answer["references"][0]["text"] or "挂牌" in answer["references"][0]["text"]

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("word/document.xml", "<w:p>轴承<w:tab/>间隙</w:p>")
    extracted = client.post(
        "/inspection/ai/knowledge/extract",
        headers=headers,
        files={"file": ("手册.docx", archive.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert extracted.json()["data"]["title"] == "手册"
    assert "轴承" in extracted.json()["data"]["text"]
    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w") as bundle:
        bundle.writestr("xl/sharedStrings.xml", "<sst><si><t>泵</t></si></sst>")
        bundle.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>3</v></c></row></sheetData></worksheet>',
        )
    sheet = client.post(
        "/inspection/ai/knowledge/extract",
        headers=headers,
        files={"file": ("台账.xlsx", workbook.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert sheet.json()["data"]["text"] == "泵\t3"
    missing = client.post(
        "/inspection/ai/knowledge/documents/delete",
        headers=headers,
        params={"docId": "missing"},
    )
    assert missing.json()["msg"] == "知识不存在"
    tokens = push({}, "u1", "t1")
    try:
        assert knowledge.delete_document(docs[0]["id"])
    finally:
        pop(tokens)


def test_copilot_reads_an_attached_text_file(ai_settings):
    import base64

    app, _knowledge = _app(ai_settings)
    client = TestClient(app)
    headers = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u1"}})}
    thread_id = str(uuid.uuid4())
    payload = {
        "threadId": thread_id,
        "runId": "run-file",
        "messages": [{
            "id": "m1",
            "role": "user",
            "content": [
                {"type": "text", "text": "这份文件说了什么"},
                {
                    "type": "document",
                    "source": {
                        "type": "data",
                        "value": base64.b64encode("泵压不超过 0.6".encode()).decode(),
                        "mimeType": "text/plain",
                    },
                    "metadata": {"filename": "手册.txt"},
                },
            ],
        }],
    }
    with client.stream("POST", "/inspection/ai/copilotkit/agent/default/run", headers=headers, json=payload) as response:
        assert response.status_code == 200
        raw = "".join(response.iter_text())
    assert "RUN_ERROR" not in raw
    stored = client.get(
        "/inspection/ai/agent/multi-chat/session/messages",
        headers=headers,
        params={"sessionId": thread_id},
    ).json()["data"]
    user = next(item for item in stored if item["role"] == "user")
    assert "这份文件说了什么" in user["content"]
    assert "[文件 手册.txt]" in user["content"]
    assert "泵压不超过 0.6" in user["content"]
    image = {
        "threadId": str(uuid.uuid4()),
        "messages": [{"role": "user", "content": [{"type": "text", "text": "看图"}, {"type": "image", "source": {"type": "data", "value": "YQ==", "mimeType": "image/png"}}]}],
    }
    with client.stream("POST", "/inspection/ai/copilotkit/agent/default/run", headers=headers, json=image) as response:
        assert "暂只支持 txt、md、csv、json、docx、pdf、xlsx" in "".join(response.iter_text())


def test_history_matches_java_window(ai_settings):
    settings = ai_settings()
    store = SessionStore(settings.ai_postgres_uri)
    session_id = store.create_session("t", "u")
    service = ChatService(settings, store, FakeOrchestrator())
    try:
        for index in range(4):
            service.memory.append(session_id, [
                HumanMessage(content=f"问{index}"),
                AIMessage(content=f"答{index}"),
            ])
        service.memory.append(session_id, [HumanMessage(content="长" * 1600)])
        history = service._history(session_id)
        assert settings.memory_window_messages == 6
        assert len(history) == 6
        assert history[-1].content == "长" * 1500 + "…"
        stored = service.memory.messages(session_id)[-1].content
        assert stored == "长" * 1600
    finally:
        service.memory.delete(session_id)
        service.memory.close()


def test_chat_model_requests_the_java_context_size():
    from app.main import build_chat_model

    settings = Settings(internal_key="", vector_provider="memory", base_url="http://127.0.0.1:9/v1")
    model = build_chat_model(settings)
    assert model.extra_body["options"]["num_ctx"] == 16384

    ollama = build_chat_model(Settings(internal_key="", vector_provider="memory", base_url="http://127.0.0.1:11434/v1"))
    assert ollama.num_ctx == 16384
    assert ollama.base_url == "http://127.0.0.1:11434"
    assert ollama.reasoning is False


def test_ollama_embeddings_use_the_langchain_client(ai_settings, monkeypatch):
    captured = {}

    class FakeEmbeddings:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def embed_query(self, text):
            return [0.1, 0.2]

    monkeypatch.setattr("langchain_ollama.OllamaEmbeddings", FakeEmbeddings)
    base = KnowledgeBase(ai_settings(base_url="http://127.0.0.1:11434/v1"))
    assert base._embed_or_none("设备") == [0.1, 0.2]
    assert captured["model"] == Settings().embed_model
    assert captured["base_url"] == "http://127.0.0.1:11434"


def test_openai_embeddings_use_the_langchain_client(ai_settings, monkeypatch):
    captured = {}

    class FakeEmbeddings:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def embed_query(self, text):
            return [0.3]

    monkeypatch.setattr("langchain_openai.OpenAIEmbeddings", FakeEmbeddings)
    base = KnowledgeBase(ai_settings(base_url="http://127.0.0.1:9/v1", api_key="k"))
    assert base._embed_or_none("设备") == [0.3]
    assert captured["base_url"] == "http://127.0.0.1:9/v1"
    assert captured["check_embedding_ctx_length"] is False


def test_session_store_isolates_operators(ai_settings):
    settings = ai_settings()
    store = SessionStore(settings.ai_postgres_uri)
    tokens = push({}, "u1")
    try:
        from app.chat import ChatService

        service = ChatService(settings, store, FakeOrchestrator())
        first = service.prepare({"message": "你好"})
        assert store.get_session(first["sessionId"])["title"] == "你好"
        service.memory.close()
    finally:
        pop(tokens)
