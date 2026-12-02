import re

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage

THINK = re.compile(r"(?is)<think>.*?</think>|<think>.*")


class ReasoningMiddleware(AgentMiddleware):
    """Thinking stays on screen. It is not sent again with the next tool call."""

    def wrap_model_call(self, request, handler):
        return handler(request.override(messages=drop_replayed_reasoning(request.messages)))

    async def awrap_model_call(self, request, handler):
        return await handler(request.override(messages=drop_replayed_reasoning(request.messages)))


def drop_replayed_reasoning(messages):
    if not messages:
        return messages
    rewritten = False
    out = []
    for message in messages:
        cleaned = _without_reasoning(message)
        rewritten = rewritten or cleaned is not message
        out.append(cleaned)
    return out if rewritten else messages


def _without_reasoning(message):
    if getattr(message, "type", "") not in ("ai", "assistant"):
        return message
    kwargs = dict(getattr(message, "additional_kwargs", None) or {})
    had_extra = "reasoning_content" in kwargs or "reasoning" in kwargs
    kwargs.pop("reasoning_content", None)
    kwargs.pop("reasoning", None)
    content, changed = _strip_content(message.content)
    if not changed and not had_extra:
        return message
    return AIMessage(
        content=content,
        tool_calls=list(getattr(message, "tool_calls", None) or []),
        additional_kwargs=kwargs,
        id=getattr(message, "id", None),
    )


def _strip_content(content):
    if isinstance(content, str):
        cleaned = THINK.sub("", content).strip()
        return cleaned, cleaned != content
    if not isinstance(content, list):
        return content, False
    kept = []
    changed = False
    for block in content:
        if isinstance(block, dict) and block.get("type") in ("thinking", "reasoning", "reasoning_content"):
            changed = True
            continue
        if isinstance(block, str):
            cleaned = THINK.sub("", block)
            changed = changed or cleaned != block
            if cleaned:
                kept.append(cleaned)
            continue
        if isinstance(block, dict) and block.get("type") == "text":
            cleaned = THINK.sub("", str(block.get("text") or ""))
            changed = changed or cleaned != block.get("text")
            if cleaned:
                kept.append({**block, "text": cleaned})
            continue
        kept.append(block)
    return kept, changed
