import json

import uuid

from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage, trim_messages

from app.agents.graph import to_history
from app.analysis import blocks_in, history_text, is_alarm_analysis, open_download, run as run_analysis
from app.ai_db import connect_ai
from app.chat.facts import OperatorFacts
from app.chat.sessions import SessionMemory, SessionStore, now_text
from app.context import current_operator
from app.errors import BusinessError
from app.runtime_config import apply_runtime

FILE_MARK = "[文件 "
FILE_TEXT_LIMIT = 8000


class ChatService:
    def __init__(self, settings, sessions: SessionStore, orchestrator):
        self.settings = settings
        self.sessions = sessions
        ai_uri = connect_ai(settings)
        self.memory = SessionMemory(ai_uri)
        knowledge = getattr(orchestrator, "knowledge", None)
        embed = getattr(knowledge, "_embed_or_none", None)
        self.facts = OperatorFacts(
            ai_uri,
            embed or (lambda _text: None),
            settings.fact_half_life_days,
        )
        self.orchestrator = orchestrator
        self.portal = getattr(orchestrator, "portal", None)

    def chat(self, body: dict | None) -> dict:
        turn = self.prepare(body)
        history = self._history(turn["sessionId"])
        history.append(HumanMessage(content=turn["message"]))
        if not self._analyzes(turn):
            self._insert_facts(history, turn)
        outcome = self._turn(turn, history)
        return self.finish(turn, outcome)

    def stream(self, body: dict | None):
        try:
            for kind, payload in self.iterate(body):
                if kind == "session":
                    yield _sse("session", {"sessionId": payload})
                elif kind == "status":
                    yield _sse("status", payload if isinstance(payload, dict) else {"phase": payload})
                elif kind == "thought":
                    yield _sse("thought", {"text": payload})
                elif kind == "answer":
                    yield _sse("answer", {"text": payload})
                elif kind == "final":
                    thought = ""
                    replies = payload.get("nodeReplies") or []
                    if replies and replies[0].get("content"):
                        thought = replies[0]["content"]
                    final = {"finalAnswer": payload.get("finalAnswer") or "", "thought": thought}
                    if payload.get("blocks"):
                        final["blocks"] = payload["blocks"]
                    yield _sse("final", final)
                    yield _sse("done", {"ok": True})
        except BusinessError as ex:
            yield _sse("error", {"message": str(ex)})
        except Exception as ex:
            message = str(ex).strip() or "执行失败"
            yield _sse("error", {"message": message})

    def iterate(self, body: dict | None, selected: str | None = None):
        turn = self.prepare(body)
        replace = bool((body or {}).get("regenerate")) and self._matches_last_user(turn)
        yield ("session", turn["sessionId"])
        yield ("status", "thinking")
        history = self._history(turn["sessionId"], drop_last_answer=replace)
        if not replace:
            history.append(HumanMessage(content=turn["message"]))
        if selected or not self._analyzes(turn):
            self._insert_facts(history, turn)
            if turn.get("memory"):
                yield ("memory", turn["memory"])
        outcome = None
        if selected:
            source = self.orchestrator.events(history, selected)
        elif self._analyzes(turn):
            yield ("status", {"phase": "tool", "node": "query", "message": "正在查询告警记录"})
            source = self._analysis_events(turn)
        else:
            source = self.orchestrator.events(history)
        for kind, payload in source:
            if kind == "outcome":
                outcome = payload
            else:
                yield (kind, payload)
        if outcome is None:
            raise BusinessError("没有返回结果")
        yield ("final", self.finish(turn, outcome, replace=replace))

    def config(self) -> dict:
        return {
            "maxHistory": max(1, self.settings.max_history),
            "memoryWindowMessages": self.settings.memory_window_messages,
            "maxMessageLength": max(100, self.settings.max_message_length),
            "enabledAgents": self.orchestrator.agent_ids(),
        }

    def create_session(self, title: str | None) -> str:
        actual = title.strip() if title and title.strip() else "新对话"
        operator = current_operator()
        return self.sessions.create_session(actual, operator)

    def sessions_of_operator(self, include_archived: bool = False) -> list[dict]:
        return self.sessions.list_sessions(current_operator(), include_archived=include_archived)

    def messages(self, session_id: str | None) -> list[dict]:
        if not session_id or not session_id.strip():
            return []
        session = self.sessions.get_session(session_id)
        if session is None or not _same(session.get("operatorId"), current_operator()):
            return []
        rows = self.memory.views(session_id)
        for row in rows:
            found = blocks_in(row.get("content"))
            if found:
                row["blocks"] = found
        return rows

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
        return deleted

    def prepare(self, body: dict | None) -> dict:
        apply_runtime(self.settings, self.orchestrator, facts=self.facts)
        if body is None:
            raise BusinessError("请求体不能为空")
        message = str(body.get("message") or "").strip()
        file_text = str(body.get("fileText") or "").strip()
        if len(file_text) > FILE_TEXT_LIMIT + 20:
            raise BusinessError("附件内容超限")
        if not message and not file_text:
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
        self._auto_title(session_id, message or file_text.split("\n", 1)[0])
        typed = message
        if file_text:
            message = f"{message}\n\n{file_text}".strip() if message else file_text
        return {"sessionId": session_id, "message": message, "typed": typed}

    def finish(self, turn: dict, outcome, replace: bool = False) -> dict:
        thought = outcome.thought or ""
        selected = outcome.selected_agent_id or ""
        used = [item for item in selected.split(",") if item] if selected else []
        response = {
            "finalAnswer": outcome.final_answer or "",
            "nodeReplies": [{"agentName": selected, "role": "assistant-thought", "content": thought}],
            "usedAgents": used,
            "sessionId": turn["sessionId"],
            "blocks": list(getattr(outcome, "blocks", None) or []),
        }
        stamped = []
        if not replace:
            stamped.append(_stamped(HumanMessage(content=turn["message"]), "user"))
        if thought.strip():
            stamped.append(_stamped(AIMessage(content=thought), "assistant-thought"))
        stamped.append(_stamped(AIMessage(content=response["finalAnswer"]), "assistant-final"))
        note = turn.get("memory")
        if note:
            previous = [] if replace else self._drop_memory(turn["sessionId"])
            stamped = [*previous, *stamped, _stamped(SystemMessage(content=note), "memory")]
        if replace:
            self.memory.replace_after_last_user(turn["sessionId"], stamped)
        else:
            self.memory.append(turn["sessionId"], stamped)
        self.sessions.touch(turn["sessionId"])
        if not self._analyzes(turn):
            self._remember(turn, response["finalAnswer"])
        return response

    def open_file(self, file_id: str):
        return open_download(self.sessions, file_id, current_operator())

    def _analyzes(self, turn: dict) -> bool:
        return is_alarm_analysis(turn["message"], self.sessions.analysis_of(turn["sessionId"]))

    def _turn(self, turn: dict, history):
        if self._analyzes(turn):
            return run_analysis(self.portal, self.sessions, turn["sessionId"], current_operator(), turn["message"])
        return self.orchestrator.run(history)

    def _analysis_events(self, turn: dict):
        outcome = run_analysis(self.portal, self.sessions, turn["sessionId"], current_operator(), turn["message"])
        if outcome.thought:
            yield ("thought", outcome.thought)
        yield ("answer", outcome.final_answer)
        yield ("outcome", outcome)

    def _matches_last_user(self, turn: dict) -> bool:
        last_user = ""
        answered = False
        for row in self.memory.views(turn["sessionId"]):
            role = row.get("role")
            if role == "user":
                last_user = (row.get("content") or "").strip()
                answered = False
            elif role == "assistant-final" and (row.get("content") or "").strip():
                answered = True
        return answered and last_user == turn["message"]

    def _history(self, session_id: str, drop_last_answer: bool = False):
        rows = [_clipped(row) for row in self.memory.views(session_id)]
        if drop_last_answer:
            while rows and rows[-1].get("role") != "user":
                rows.pop()
        return trim_messages(
            to_history(rows),
            max_tokens=self.settings.memory_window_messages,
            token_counter=len,
            strategy="last",
            include_system=True,
        )

    def _insert_facts(self, history, turn) -> None:
        typed = str(turn.get("typed") or "").strip()
        if not typed:
            return
        try:
            note = self.facts.recall(current_operator(), typed)
        except Exception:
            return
        if not note:
            return
        turn["memory"] = note
        message = SystemMessage(content=note, additional_kwargs={"role": "memory"})
        if history and _is_memory(history[0]):
            history[0] = message
        else:
            history.insert(0, message)

    def _drop_memory(self, session_id: str) -> list:
        removals = []
        for message in self.memory.messages(session_id):
            extra = getattr(message, "additional_kwargs", None) or {}
            if extra.get("role") == "memory" and getattr(message, "id", None):
                removals.append(RemoveMessage(id=message.id))
        return removals

    def _remember(self, turn, answer: str) -> None:
        # shortcut: distill blocks the reply; move it off the request when this call shows up in latency
        typed = str(turn.get("typed") or "").strip()
        if not typed:
            return
        model = getattr(self.orchestrator, "model", None)
        if model is None:
            return
        try:
            self.facts.distill(model, current_operator(), turn["sessionId"], typed, answer or "")
        except Exception:
            return

    def _assert_owns(self, session_id, operator: str) -> None:
        if not session_id or not str(session_id).strip():
            return
        session = self.sessions.get_session(str(session_id))
        if session is None:
            return
        if not _same(session.get("operatorId"), operator):
            raise BusinessError("无权访问该会话")

    def _auto_title(self, session_id: str, message: str) -> None:
        session = self.sessions.get_session(session_id)
        if session is None:
            return
        title = (session.get("title") or "").strip()
        if title and title not in ("新对话", "AI Multi-Agent Session"):
            return
        if self.memory.messages(session_id):
            return
        generated = _title(message)
        if generated:
            self.sessions.update_title(session_id, generated)


def _is_memory(message) -> bool:
    extra = getattr(message, "additional_kwargs", None) or {}
    return extra.get("role") == "memory"


def _same(stored, current) -> bool:
    return _norm(stored) == _norm(current)


def _norm(operator) -> str:
    if operator is None or not str(operator).strip():
        return ""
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
    content = history_text((row.get("content") or "").strip())
    # shortcut: a file turn keeps one excerpt; raise this when history is summarized instead of clipped
    limit = FILE_TEXT_LIMIT + 20 if FILE_MARK in content else 1500
    if len(content) > limit:
        content = content[:limit] + "…"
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
