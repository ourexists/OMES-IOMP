import json

import uuid

from langchain_core.messages import AIMessage, HumanMessage

from app.context import current_operator
from app.errors import BusinessError
from app.graph import to_history
from app.sessions import SessionMemory, SessionStore, now_text


class ChatService:
    def __init__(self, settings, sessions: SessionStore, orchestrator):
        self.settings = settings
        self.sessions = sessions
        self.memory = SessionMemory(settings.postgres_uri)
        self.orchestrator = orchestrator

    def chat(self, body: dict | None) -> dict:
        turn = self.prepare(body)
        history = self._history(turn["sessionId"])
        history.append(HumanMessage(content=turn["message"]))
        outcome = self.orchestrator.run(history)
        return self.finish(turn, outcome)

    def stream(self, body: dict | None):
        try:
            turn = self.prepare(body)
        except BusinessError as ex:
            yield _sse("error", {"message": str(ex)})
            return
        yield _sse("session", {"sessionId": turn["sessionId"]})
        yield _sse("status", {"phase": "thinking"})
        history = self._history(turn["sessionId"])
        history.append(HumanMessage(content=turn["message"]))
        try:
            outcome = None
            for kind, payload in self.orchestrator.events(history):
                if kind == "status":
                    yield _sse("status", {"phase": payload})
                elif kind == "thought":
                    yield _sse("thought", {"text": payload})
                elif kind == "answer":
                    yield _sse("answer", {"text": payload})
                elif kind == "outcome":
                    outcome = payload
            if outcome is None:
                raise BusinessError("没有返回结果")
            response = self.finish(turn, outcome)
            thought = ""
            replies = response.get("nodeReplies") or []
            if replies and replies[0].get("content"):
                thought = replies[0]["content"]
            yield _sse("final", {"finalAnswer": response.get("finalAnswer") or "", "thought": thought})
            yield _sse("done", {"ok": True})
        except BusinessError as ex:
            yield _sse("error", {"message": str(ex)})
        except Exception as ex:
            message = str(ex).strip() or "执行失败"
            yield _sse("error", {"message": message})

    def config(self) -> dict:
        return {
            "maxHistory": max(1, self.settings.max_history),
            "memoryWindowMessages": self.settings.memory_window_messages,
            "shortTermTtlMinutes": max(1, self.settings.short_term_ttl_minutes),
            "maxMessageLength": max(100, self.settings.max_message_length),
            "enabledAgents": self.orchestrator.agent_ids(),
        }

    def create_session(self, title: str | None) -> str:
        actual = title.strip() if title and title.strip() else "新对话"
        operator = current_operator()
        session_id = self.sessions.create_session(actual, operator)
        self.sessions.save_audit(session_id, operator, "create-session", True, actual)
        return session_id

    def sessions_of_operator(self) -> list[dict]:
        return self.sessions.list_sessions(current_operator())

    def messages(self, session_id: str | None) -> list[dict]:
        if not session_id or not session_id.strip():
            return []
        session = self.sessions.get_session(session_id)
        if session is None or not _same(session.get("operatorId"), current_operator()):
            return []
        return self.memory.views(session_id)

    def delete_session(self, session_id: str | None) -> bool:
        if not session_id or not session_id.strip():
            return False
        operator = current_operator()
        session = self.sessions.get_session(session_id)
        if session is None or not _same(session.get("operatorId"), operator):
            return False
        deleted = self.sessions.delete_session(session_id)
        if deleted:
            self.memory.delete(session_id)
        self.sessions.save_audit(session_id, operator, "delete-session", deleted, "ok" if deleted else "session not found")
        return deleted

    def prepare(self, body: dict | None) -> dict:
        if body is None:
            raise BusinessError("请求体不能为空")
        message = str(body.get("message") or "").strip()
        if not message:
            raise BusinessError("消息不能为空")
        limit = max(100, self.settings.max_message_length)
        if len(message) > limit:
            raise BusinessError(f"消息长度超限，最大允许 {limit} 字符")
        operator = current_operator()
        session_id = body.get("sessionId")
        self._assert_owns(session_id, operator)
        if not session_id or not str(session_id).strip():
            session_id = self.create_session("新对话")
        else:
            session_id = str(session_id).strip()
        self._auto_title(session_id, message, operator)
        return {"operator": operator, "sessionId": session_id, "message": message}

    def finish(self, turn: dict, outcome) -> dict:
        thought = outcome.thought or ""
        selected = outcome.selected_agent_id or ""
        used = [item for item in selected.split(",") if item] if selected else []
        response = {
            "finalAnswer": outcome.final_answer or "",
            "nodeReplies": [{"agentName": selected, "role": "assistant-thought", "content": thought}],
            "usedAgents": used,
            "sessionId": turn["sessionId"],
        }
        stamped = [_stamped(HumanMessage(content=turn["message"]), "user")]
        if thought.strip():
            stamped.append(_stamped(AIMessage(content=thought), "assistant-thought"))
        stamped.append(_stamped(AIMessage(content=response["finalAnswer"]), "assistant-final"))
        self.memory.append(turn["sessionId"], stamped)
        self.sessions.touch(turn["sessionId"])
        self.sessions.save_audit(turn["sessionId"], turn["operator"], "multi-chat", True, "used agents: " + selected)
        return response

    def _history(self, session_id: str):
        rows = [_clipped(row) for row in self.memory.views(session_id)]
        messages = to_history(rows)
        window = self.settings.memory_window_messages
        if len(messages) <= window:
            return messages
        return messages[-window:]

    def _assert_owns(self, session_id, operator: str) -> None:
        if not session_id or not str(session_id).strip():
            return
        session = self.sessions.get_session(str(session_id))
        if session is None:
            return
        if not _same(session.get("operatorId"), operator):
            raise BusinessError("无权访问该会话")

    def _auto_title(self, session_id: str, message: str, operator: str) -> None:
        session = self.sessions.get_session(session_id)
        if session is None:
            return
        title = (session.get("title") or "").strip()
        if title and title not in ("新对话", "AI Multi-Agent Session"):
            return
        if self.memory.messages(session_id):
            return
        generated = _title(message)
        if not generated:
            return
        if self.sessions.update_title(session_id, generated):
            self.sessions.save_audit(session_id, operator, "rename-session", True, generated)


def _same(stored, current) -> bool:
    return _norm(stored) == _norm(current)


def _norm(operator) -> str:
    if operator is None or not str(operator).strip():
        return "anonymous"
    return str(operator).strip()


def _stamped(message, role: str):
    message.additional_kwargs = {
        **(message.additional_kwargs or {}),
        "role": role,
        "createdAt": now_text(),
    }
    if not message.id:
        message.id = str(uuid.uuid4())
    return message


def _clipped(row: dict) -> dict:
    """History sent to the model, not the copy shown in the chat."""
    content = (row.get("content") or "").strip()
    if len(content) > 1500:
        content = content[:1500] + "…"
    if content == row.get("content"):
        return row
    return {**row, "content": content}


def _title(message: str) -> str:
    normalized = " ".join(message.split())
    if not normalized:
        return ""
    if len(normalized) <= 24:
        return normalized
    return normalized[:24] + "..."


def _sse(event: str, data: dict) -> str:
    return f"event:{event}\ndata:{json.dumps(data, ensure_ascii=False)}\n\n"
