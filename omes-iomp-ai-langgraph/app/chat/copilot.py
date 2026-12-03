"""CopilotKit multi-route runtime. The browser talks to these routes; the turn still goes through ChatService."""

import base64
import json
import threading
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from app.agents.graph import SPECS
from app.agents.speech import peel_context_summary
from app.chat.service import FILE_TEXT_LIMIT
from app.context import current_operator
from app.errors import BusinessError
from app.knowledge import MAX_BYTES
from app.toolkits import read_attachment

PREFIX = "/inspection/ai/copilotkit"
DEFAULT_AGENT = "default"
_runs: dict[str, threading.Event] = {}
_runs_lock = threading.Lock()


def register_copilot(app, chat, stream, bound) -> None:
    @app.get(PREFIX + "/info", tags=["CopilotKit"], summary="CopilotKit 运行时与执行器")
    def info(request: Request):
        with bound(request):
            return _info(chat)

    @app.post(PREFIX + "/agent/{agent_id}/run", tags=["CopilotKit"], summary="CopilotKit 对话（AG-UI SSE）")
    async def run(agent_id: str, request: Request):
        if agent_id not in _agent_ids(chat):
            return _missing(agent_id)
        body = await request.json()
        return stream(request, lambda: _run(chat, agent_id, body))

    @app.post(PREFIX + "/agent/{agent_id}/connect", tags=["CopilotKit"], summary="重连会话并回放消息")
    async def connect(agent_id: str, request: Request):
        if agent_id not in _agent_ids(chat):
            return _missing(agent_id)
        raw = await request.body()
        body = json.loads(raw) if raw else {}
        with bound(request):
            chunks = list(_connect(chat, body))
        return _sse(iter(chunks))

    @app.post(PREFIX + "/agent/{agent_id}/stop/{thread_id}", tags=["CopilotKit"], summary="停止进行中的对话")
    def stop(agent_id: str, thread_id: str, request: Request):
        with bound(request):
            if agent_id not in _agent_ids(chat):
                return _missing(agent_id)
            _request_stop(thread_id)
            return {"stopped": True}

    @app.get(PREFIX + "/threads", tags=["CopilotKit"], summary="当前操作人的会话")
    def threads(request: Request, includeArchived: bool = False, agentId: str | None = None):
        with bound(request):
            if agentId and agentId != DEFAULT_AGENT:
                return {"threads": []}
            rows = []
            for item in chat.sessions_of_operator(include_archived=includeArchived):
                rows.append({
                    "id": item.get("sessionId"),
                    "agentId": DEFAULT_AGENT,
                    "name": item.get("title") or "新对话",
                    "archived": bool(item.get("archived")),
                    "createdAt": item.get("createdAt"),
                    "updatedAt": item.get("updatedAt"),
                })
            return {"threads": rows}

    @app.get(PREFIX + "/threads/{thread_id}/messages", tags=["CopilotKit"], summary="会话消息")
    def thread_messages(thread_id: str, request: Request):
        with bound(request):
            return {"messages": _visible(chat, thread_id)}

    @app.get(PREFIX + "/threads/{thread_id}/events", tags=["CopilotKit"], summary="会话事件")
    def thread_events(thread_id: str, request: Request):
        with bound(request):
            return {"events": []}

    @app.get(PREFIX + "/threads/{thread_id}/state", tags=["CopilotKit"], summary="会话状态")
    def thread_state(thread_id: str, request: Request):
        with bound(request):
            _visible(chat, thread_id)
            return {"state": {}}

    @app.patch(PREFIX + "/threads/{thread_id}", tags=["CopilotKit"], summary="重命名或恢复会话")
    async def rename_thread(thread_id: str, request: Request):
        body = await request.json()
        with bound(request):
            if not _owns(chat, thread_id):
                return JSONResponse(status_code=404, content={"error": "Thread not found"})
            payload = body or {}
            changed = False
            name = None
            if "name" in payload:
                name = str(payload.get("name") or "").strip()
                if not name:
                    return JSONResponse(status_code=400, content={"error": "name required"})
                chat.sessions.update_title(thread_id, name)
                changed = True
            if payload.get("archived") is False:
                chat.sessions.set_archived(thread_id, False)
                changed = True
            if not changed:
                return JSONResponse(status_code=400, content={"error": "name required"})
            if name is None:
                session = chat.sessions.get_session(thread_id)
                name = (session or {}).get("title")
            return {"id": thread_id, "name": name}

    @app.post(PREFIX + "/threads/{thread_id}/archive", tags=["CopilotKit"], summary="归档会话")
    async def archive_thread(thread_id: str, request: Request):
        await request.body()
        with bound(request):
            if not _owns(chat, thread_id):
                return JSONResponse(status_code=404, content={"error": "Thread not found"})
            chat.sessions.set_archived(thread_id, True)
            return Response(status_code=204)

    @app.delete(PREFIX + "/threads/{thread_id}", tags=["CopilotKit"], summary="删除会话")
    def delete_thread(thread_id: str, request: Request):
        with bound(request):
            chat.delete_session(thread_id)
            return Response(status_code=204)

    @app.post(PREFIX + "/threads/clear", tags=["CopilotKit"], summary="清空本地线程缓存")
    def clear_threads(request: Request):
        with bound(request):
            # shortcut: 会话在 postgres 里，这个接口只满足 CopilotKit 的 204，不删历史
            return Response(status_code=204)


def _info(chat) -> dict:
    enabled = set(chat.orchestrator.agent_ids())
    agents = {
        DEFAULT_AGENT: _describe(
            DEFAULT_AGENT,
            "按问题路由到设备、告警、巡检、场景、健康、计划、产线、运维或知识库",
        )
    }
    for spec in SPECS:
        if spec.agent_id in enabled:
            agents[spec.agent_id] = _describe(spec.agent_id, spec.description)
    return {
        "version": "1.0.1",
        "agents": agents,
        "audioFileTranscriptionEnabled": False,
        "mode": "sse",
        "threadEndpoints": {
            "list": True,
            "inspect": True,
            "mutations": True,
            "realtimeMetadata": False,
        },
        "a2uiEnabled": False,
        "openGenerativeUIEnabled": False,
        "telemetryDisabled": True,
    }


def _describe(name: str, description: str) -> dict:
    return {
        "name": name,
        "description": description,
        "className": "OmesAgent",
        "capabilities": {
            "tools": {"supported": True, "clientProvided": False},
            "transport": {"streaming": True},
            "humanInTheLoop": {"interrupts": False},
        },
    }


def _agent_ids(chat) -> set[str]:
    return {DEFAULT_AGENT, *chat.orchestrator.agent_ids()}


def _missing(agent_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"error": "Agent not found", "message": f"Agent '{agent_id}' does not exist"},
    )


def _run(chat, agent_id: str, body: dict):
    stop = None
    thread_id = str((body or {}).get("threadId") or "").strip() or str(uuid.uuid4())
    run_id = str((body or {}).get("runId") or "").strip() or str(uuid.uuid4())
    text_id = str(uuid.uuid4())
    thought_id = str(uuid.uuid4())
    text_open = False
    thought_open = False
    try:
        yield _event({"type": "RUN_STARTED", "threadId": thread_id, "runId": run_id})
        text, file_text = _last_user_turn(body)
        if not text and not file_text:
            raise BusinessError("消息不能为空")
        stop = _begin(thread_id)
        chat.sessions.ensure_session(thread_id, "新对话", current_operator())
        selected = None if agent_id == DEFAULT_AGENT else agent_id
        request_body = {"message": text, "sessionId": thread_id, "fileText": file_text}
        if ((body or {}).get("forwardedProps") or {}).get("regenerate") is True:
            request_body["regenerate"] = True
        sent_answer = ""
        sent_thought = ""
        cancelled = False
        finished = False
        for kind, payload in chat.iterate(request_body, selected):
            if stop.is_set():
                # shortcut: 停在下一次事件。未走到 final 时回答不入库，刷新后以会话记录为准
                cancelled = True
                break
            if kind == "status" and payload in ("thinking", "tool") and not thought_open and not text_open:
                thought_open = True
                yield _event({"type": "REASONING_MESSAGE_START", "messageId": thought_id, "role": "reasoning"})
            elif kind == "memory":
                memory_id = str(uuid.uuid4())
                text = str(payload or "")
                if text:
                    yield _event({"type": "REASONING_MESSAGE_START", "messageId": memory_id, "role": "reasoning"})
                    yield _event({"type": "REASONING_MESSAGE_CONTENT", "messageId": memory_id, "delta": text})
                    yield _event({"type": "REASONING_MESSAGE_END", "messageId": memory_id})
            elif kind == "thought":
                sent_thought, delta = _grow(sent_thought, str(payload or ""))
                if not delta:
                    continue
                if not thought_open:
                    thought_open = True
                    yield _event({"type": "REASONING_MESSAGE_START", "messageId": thought_id, "role": "reasoning"})
                yield _event({"type": "REASONING_MESSAGE_CONTENT", "messageId": thought_id, "delta": delta})
            elif kind in ("answer", "final"):
                if kind == "final":
                    finished = True
                if thought_open:
                    thought_open = False
                    yield _event({"type": "REASONING_MESSAGE_END", "messageId": thought_id})
                current = str(payload or "") if kind == "answer" else str(payload.get("finalAnswer") or "")
                sent_answer, delta = _grow(sent_answer, current)
                if not delta:
                    continue
                if not text_open:
                    text_open = True
                    yield _event({"type": "TEXT_MESSAGE_START", "messageId": text_id, "role": "assistant"})
                yield _event({"type": "TEXT_MESSAGE_CONTENT", "messageId": text_id, "delta": delta})
        if not finished and stop is not None and stop.is_set():
            cancelled = True
        if thought_open:
            yield _event({"type": "REASONING_MESSAGE_END", "messageId": thought_id})
        if text_open:
            yield _event({"type": "TEXT_MESSAGE_END", "messageId": text_id})
        finished_event = {"type": "RUN_FINISHED", "threadId": thread_id, "runId": run_id}
        if cancelled:
            finished_event["outcome"] = {"type": "cancelled"}
        yield _event(finished_event)
    except BusinessError as ex:
        if thought_open:
            yield _event({"type": "REASONING_MESSAGE_END", "messageId": thought_id})
        if text_open:
            yield _event({"type": "TEXT_MESSAGE_END", "messageId": text_id})
        yield _event({"type": "RUN_ERROR", "message": str(ex)})
    except Exception as ex:
        if thought_open:
            yield _event({"type": "REASONING_MESSAGE_END", "messageId": thought_id})
        if text_open:
            yield _event({"type": "TEXT_MESSAGE_END", "messageId": text_id})
        yield _event({"type": "RUN_ERROR", "message": str(ex).strip() or "执行失败"})
    finally:
        if stop is not None:
            _end(thread_id, stop)


def _connect(chat, body: dict):
    thread_id = str((body or {}).get("threadId") or "").strip() or str(uuid.uuid4())
    run_id = str((body or {}).get("runId") or "").strip() or str(uuid.uuid4())
    yield _event({"type": "RUN_STARTED", "threadId": thread_id, "runId": run_id})
    yield _event({"type": "MESSAGES_SNAPSHOT", "messages": _visible(chat, thread_id)})
    yield _event({"type": "RUN_FINISHED", "threadId": thread_id, "runId": run_id})


def _visible(chat, thread_id: str) -> list[dict]:
    if not thread_id:
        return []
    session = chat.sessions.get_session(thread_id)
    if session is not None and session.get("operatorId") != current_operator():
        return []
    messages = []
    for item in chat.messages(thread_id):
        role = item.get("role")
        if role == "user":
            mapped = "user"
        elif role == "assistant-final":
            mapped = "assistant"
        elif role == "assistant-thought":
            mapped = "reasoning"
        elif role == "memory":
            mapped = "reasoning"
        else:
            continue
        content = str(item.get("content") or "").strip()
        if role == "assistant-final":
            note, content = peel_context_summary(content)
            if note:
                messages.append({
                    "id": f"{item.get('id') or uuid.uuid4()}-context",
                    "role": "reasoning",
                    "content": note,
                })
        if not content:
            continue
        messages.append({"id": item.get("id") or str(uuid.uuid4()), "role": mapped, "content": content})
    return messages


def _owns(chat, thread_id: str) -> bool:
    session = chat.sessions.get_session(thread_id)
    return session is not None and session.get("operatorId") == current_operator()


def _last_user_turn(body: dict | None) -> tuple[str, str]:
    # shortcut: 服务端自己保存历史，这里只送最后一条用户消息。重新生成带 regenerate，替换上一轮回答。
    messages = (body or {}).get("messages") or []
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        return _content_parts(message.get("content"))
    return "", ""


def _content_parts(content) -> tuple[str, str]:
    if isinstance(content, str):
        return content.strip(), ""
    if not isinstance(content, list):
        return "", ""
    texts = []
    files = []
    for part in content:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, dict) and part.get("type") == "document":
            files.append(_document_text(part))
        elif isinstance(part, dict) and part.get("type") in ("image", "audio", "video"):
            raise BusinessError("暂只支持 txt、md、csv、json、docx、pdf、xlsx")
        elif isinstance(part, dict) and part.get("text"):
            texts.append(str(part["text"]))
    typed = "\n".join(part.strip() for part in texts if part and str(part).strip()).strip()
    file_text = "\n\n".join(part for part in files if part).strip()
    if len(file_text) > FILE_TEXT_LIMIT:
        file_text = file_text[:FILE_TEXT_LIMIT] + "…（文件过长，已截断）"
    return typed, file_text


_MIME_EXT = {
    "text/plain": "txt",
    "text/markdown": "md",
    "text/csv": "csv",
    "application/json": "json",
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
}


def _document_text(part: dict) -> str:
    source = part.get("source") if isinstance(part.get("source"), dict) else {}
    if source.get("type") != "data" or not source.get("value"):
        raise BusinessError("文件内容缺失")
    raw = str(source.get("value"))
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    if len(raw) > (MAX_BYTES * 4 // 3) + 64:
        raise BusinessError("文件不能超过 8MB")
    try:
        data = base64.b64decode(raw, validate=False)
    except Exception as ex:
        raise BusinessError("文件内容无法读取") from ex
    name = str((part.get("metadata") or {}).get("filename") or "").strip() or "附件"
    mime = str(source.get("mimeType") or "").split(";", 1)[0].strip().lower()
    leaf = name.replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in leaf and mime in _MIME_EXT:
        name = f"{name}.{_MIME_EXT[mime]}"
    try:
        text = read_attachment(name, data)
    except BusinessError as ex:
        message = "文件里没有可读文字" if str(ex) == "文件里没有可入库的文字" else str(ex)
        raise BusinessError(message) from ex
    return f"[文件 {name}]\n{text}"


def _grow(previous: str, current: str) -> tuple[str, str]:
    if not current:
        return previous, ""
    if current.startswith(previous):
        return current, current[len(previous):]
    return previous, ""


def _event(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _sse(chunks):
    return StreamingResponse(
        chunks,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _begin(thread_id: str) -> threading.Event:
    event = threading.Event()
    with _runs_lock:
        _runs[thread_id] = event
    return event


def _end(thread_id: str, event: threading.Event) -> None:
    with _runs_lock:
        if _runs.get(thread_id) is event:
            del _runs[thread_id]


def _request_stop(thread_id: str) -> None:
    with _runs_lock:
        event = _runs.get(thread_id)
    if event is not None:
        event.set()
