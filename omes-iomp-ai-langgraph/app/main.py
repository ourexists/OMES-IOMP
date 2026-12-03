import asyncio
import json
import threading
from contextlib import contextmanager

from fastapi import Body, FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from app.chat import ChatService
from app.chat.copilot import register_copilot
from app.config import Settings, ollama_host
from app.context import current_operator, operator_from_header, pop, push
from app.errors import BusinessError
from app.knowledge import KnowledgeBase, read_file, title_of
from app.portal import PortalClient
from app.schemas import (
    AGENT,
    KNOWLEDGE,
    ApiResponse,
    AskRequest,
    AskResult,
    ChatConfig,
    ChatRequest,
    ChatResult,
    Deleted,
    DocumentList,
    ExtractResult,
    IngestRequest,
    IngestResult,
    KnowledgeDeleted,
    MessageView,
    ReindexRequest,
    ReindexResult,
    SessionCreate,
    SessionCreated,
    SessionView,
)
from app.chat.sessions import SessionStore


def build_chat_model(settings: Settings):
    host = ollama_host(settings.base_url)
    if host:
        from langchain_ollama import ChatOllama

        # Ollama 0.40 的 /v1/chat/completions 会丢掉 num_ctx，模型按 4096 加载，工具列表塞不进去
        # qwen3 默认先写很长的思考，界面收不到这段字，只能干等「正在思考」
        return ChatOllama(
            model=settings.chat_model,
            base_url=host,
            temperature=0,
            num_ctx=16384,
            reasoning=False,
            client_kwargs={"timeout": 115},
        )
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.chat_model,
        api_key=settings.api_key or "docker",
        base_url=settings.base_url,
        temperature=0,
        timeout=115,
        extra_body={"options": {"num_ctx": 16384}},
    )


def ok(data):
    return {"code": 200, "msg": "操作成功", "data": data}


def _stream(request: Request, settings: Settings, producer):
    """One worker thread owns the request headers for the whole turn. Starlette resumes a sync generator on different threads."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def worker():
        tokens = None
        try:
            if settings.internal_key and request.headers.get("x-omes-internal-key") != settings.internal_key:
                raise BusinessError("invalid internal service key", 405)
            tokens = push(request.headers, operator_from_header(request.headers.get("x-route-era-user")))
            for chunk in producer():
                loop.call_soon_threadsafe(queue.put_nowait, chunk)
        except Exception as ex:
            loop.call_soon_threadsafe(queue.put_nowait, ex)
        finally:
            if tokens is not None:
                pop(tokens)
            loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=worker, daemon=True).start()

    async def generate():
        while True:
            item = await queue.get()
            if item is None:
                break
            if isinstance(item, Exception):
                message = str(item).strip() or "执行失败"
                yield f"event:error\ndata:{json.dumps({'message': message}, ensure_ascii=False)}\n\n"
                break
            yield item

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def create_app(
    settings: Settings | None = None,
    chat: ChatService | None = None,
    knowledge: KnowledgeBase | None = None,
) -> FastAPI:
    settings = settings or Settings()
    if chat is None:
        from app.agents import Orchestrator

        model = build_chat_model(settings)
        knowledge = knowledge or KnowledgeBase(settings, model)
        chat = ChatService(
            settings,
            SessionStore(settings.session_db),
            Orchestrator(model, PortalClient(settings.portal_base_url), knowledge, settings.portal_tsv),
        )
    elif knowledge is None:
        knowledge = KnowledgeBase(settings)
    app = FastAPI(
        title="OMES AI LangGraph",
        version="1.0.1",
        description="与 omes-iomp-ai 相同的应用接口。打开 /docs 查看对话、会话和知识库。",
        openapi_tags=[
            {"name": AGENT, "description": "多执行器对话、流式输出和会话"},
            {"name": KNOWLEDGE, "description": "巡检知识的入库、检索和同步"},
        ],
    )
    app.state.settings = settings
    app.state.chat = chat
    app.state.knowledge = knowledge

    @app.exception_handler(BusinessError)
    async def business_error(_, exc: BusinessError):
        return JSONResponse(status_code=200, content={"code": exc.code, "msg": str(exc), "data": None})

    @app.exception_handler(Exception)
    async def unexpected(_, exc: Exception):
        return JSONResponse(status_code=500, content={"code": 500, "msg": "系统错误,请联系管理员!", "data": None})

    @contextmanager
    def bound(request: Request):
        if settings.internal_key and request.headers.get("x-omes-internal-key") != settings.internal_key:
            raise BusinessError("invalid internal service key", 405)
        tokens = push(request.headers, operator_from_header(request.headers.get("x-route-era-user")))
        try:
            yield
        finally:
            pop(tokens)

    @app.post(
        "/inspection/ai/agent/multi-chat",
        tags=[AGENT],
        summary="多Agent对话（含自定义子Agent）",
        response_model=ApiResponse[ChatResult],
    )
    def multi_chat(body: ChatRequest, request: Request):
        with bound(request):
            return ok(chat.chat(body.model_dump()))

    @app.post(
        "/inspection/ai/agent/multi-chat/stream",
        tags=[AGENT],
        summary="多Agent对话流式输出（SSE）",
        description="事件依次为 session、status、thought、answer、final、done。失败时事件名为 error。",
        response_class=StreamingResponse,
    )
    async def multi_chat_stream(body: ChatRequest, request: Request):
        payload = body.model_dump()
        return _stream(request, settings, lambda: chat.stream(payload))

    @app.get(
        "/inspection/ai/agent/multi-chat/config",
        tags=[AGENT],
        summary="获取多Agent产品化配置",
        response_model=ApiResponse[ChatConfig],
    )
    def multi_chat_config(request: Request):
        with bound(request):
            return ok(chat.config())

    @app.post(
        "/inspection/ai/agent/multi-chat/session/create",
        tags=[AGENT],
        summary="创建多Agent会话",
        response_model=ApiResponse[SessionCreated],
    )
    def create_session(request: Request, body: SessionCreate | None = Body(default=None)):
        with bound(request):
            title = None if body is None else body.title
            return ok({"sessionId": chat.create_session(title)})

    @app.get(
        "/inspection/ai/agent/multi-chat/session/list",
        tags=[AGENT],
        summary="查询多Agent会话列表",
        response_model=ApiResponse[list[SessionView]],
    )
    def session_list(request: Request):
        with bound(request):
            return ok(chat.sessions_of_operator())

    @app.get(
        "/inspection/ai/agent/multi-chat/session/messages",
        tags=[AGENT],
        summary="查询会话消息列表",
        response_model=ApiResponse[list[MessageView]],
    )
    def session_messages(request: Request, sessionId: str):
        with bound(request):
            return ok(chat.messages(sessionId))

    @app.post(
        "/inspection/ai/agent/multi-chat/session/delete",
        tags=[AGENT],
        summary="删除会话",
        response_model=ApiResponse[Deleted],
    )
    def delete_session(request: Request, sessionId: str):
        with bound(request):
            return ok({"deleted": chat.delete_session(sessionId), "sessionId": sessionId})

    @app.get(
        "/inspection/ai/files/{file_id}/download",
        tags=[AGENT],
        summary="下载对话里生成的文件",
    )
    def download_file(file_id: str, request: Request):
        with bound(request):
            path, name = chat.open_file(file_id)
            return FileResponse(path, filename=name)

    @app.get(
        "/inspection/ai/knowledge/documents",
        tags=[KNOWLEDGE],
        summary="知识库文档列表",
        response_model=ApiResponse[DocumentList],
    )
    def documents(request: Request):
        with bound(request):
            current_operator()
            return ok({"documents": knowledge.list_documents(), "provider": knowledge.provider_summary()})

    @app.post(
        "/inspection/ai/knowledge/documents/delete",
        tags=[KNOWLEDGE],
        summary="删除一篇知识",
        response_model=ApiResponse[KnowledgeDeleted],
    )
    def delete_document(request: Request, docId: str):
        with bound(request):
            current_operator()
            if not docId.strip() or not knowledge.delete_document(docId):
                raise BusinessError("知识不存在")
            return ok({"deleted": True})

    @app.post(
        "/inspection/ai/knowledge/ask",
        tags=[KNOWLEDGE],
        summary="知识库检索问答",
        response_model=ApiResponse[AskResult],
    )
    def ask(request: Request, body: AskRequest):
        with bound(request):
            question = str(body.question or "")
            if not question.strip():
                raise BusinessError("问题不能为空")
            return ok(knowledge.ask(question, body.topK))

    @app.post(
        "/inspection/ai/knowledge/extract",
        tags=[KNOWLEDGE],
        summary="从上传文件抽出正文，确认后再入库",
        response_model=ApiResponse[ExtractResult],
    )
    async def extract(request: Request, file: UploadFile = File(...)):
        data = await file.read()
        with bound(request):
            return ok({"text": read_file(file.filename, data), "title": title_of(file.filename)})

    @app.post(
        "/inspection/ai/knowledge/ingest",
        tags=[KNOWLEDGE],
        summary="知识库上传入库（结构化/非结构化）",
        response_model=ApiResponse[IngestResult],
    )
    def ingest(request: Request, body: IngestRequest):
        with bound(request):
            current_operator()
            return ok({"ingested": knowledge.ingest(body.model_dump()), "provider": knowledge.provider_summary()})

    @app.post(
        "/inspection/ai/knowledge/reindex",
        tags=[KNOWLEDGE],
        summary="同步巡检记录到知识库，只替换巡检案例",
        response_model=ApiResponse[ReindexResult],
    )
    def reindex(request: Request, body: ReindexRequest | None = Body(default=None)):
        with bound(request):
            current_operator()
            limit = None if body is None else body.limit
            indexed = knowledge.reindex(PortalClient(settings.portal_base_url), limit)
            return ok({"indexed": indexed, "provider": knowledge.provider_summary()})

    register_copilot(app, chat, lambda request, producer: _stream(request, settings, producer), bound)
    return app


if __name__ == "__main__":
    import uvicorn

    application = create_app()
    uvicorn.run(application, host="0.0.0.0", port=application.state.settings.port)
