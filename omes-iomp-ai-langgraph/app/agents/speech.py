import re

STEMS = "device|alarm|inspection|scene|health|dispatch|production|ops|knowledge"
THINKER_NAME = re.compile(rf"(?i)(?:{STEMS})[\s-]*agent\b|智能代理|智能体|\bagents?\b")
THINKER_ROSTER = re.compile(rf"(?i)(?:{STEMS})(?:\s*[&、,/，]\s*(?:{STEMS}))+")
# shortcut: only strips these English stems when they sit on a list separator, upgrade if a real device name uses them that way
THINKER_DANGLING = re.compile(
    rf"(?i)(?:{STEMS})\s*[&、,/，]\s*|\s*[&、,/，]\s*(?:{STEMS})(?=[\s）)。；;，,|]|$)")
THINK_TAG = re.compile(r"(?is)<think>(.*?)</think>")
CONTEXT_NOTE = "Here is a summary of the conversation to date:"
# shortcut: the saved summary is English and the answer continues at the first CJK run; upgrade when summaries are written in Chinese
CJK = re.compile(r"[\u3400-\u9fff]")


def hide_thinker_names(text: str | None) -> str:
    if not text:
        return ""
    cleaned = THINKER_NAME.sub("", text)
    cleaned = THINKER_ROSTER.sub("", cleaned)
    cleaned = THINKER_DANGLING.sub("", cleaned)
    cleaned = re.sub(r"[（(]\s*[）)]", "", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return "\n".join(line.strip() for line in cleaned.splitlines()).strip()


def split_think(text: str | None) -> tuple[str, str]:
    if not text:
        return "", ""
    thoughts: list[str] = []

    def keep(match: re.Match) -> str:
        bit = match.group(1).strip()
        if bit:
            thoughts.append(bit)
        return ""

    answer = THINK_TAG.sub(keep, text).strip()
    return answer, "\n\n".join(thoughts)


def thought_beside(thought: str | None, answer: str | None) -> str:
    if thought is None or not thought.strip():
        return ""
    answer_key = plain(answer)
    kept: list[str] = []
    keys: list[str] = []
    for part in re.split(r"\n\n+", thought):
        bit = part.strip()
        key = plain(bit)
        if not key or key == answer_key or key in keys:
            continue
        kept.append(bit)
        keys.append(key)
    joined = "\n\n".join(kept).strip()
    if not joined or plain(joined) == answer_key:
        return ""
    return joined


def plain(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", "", text)


def context_note(message) -> str:
    extra = getattr(message, "additional_kwargs", None) or {}
    if extra.get("lc_source") != "summarization":
        return ""
    text, _ = message_parts(message)
    return text.strip()


def peel_context_summary(text: str | None) -> tuple[str, str]:
    raw = text or ""
    start = raw.find(CONTEXT_NOTE)
    if start < 0 or raw[:start].strip() or "SESSION INTENT" not in raw[start:]:
        return "", raw
    body = raw[start:]
    found = CJK.search(body)
    if not found:
        return body.replace(CONTEXT_NOTE, "", 1).strip(), ""
    note = body[: found.start()].replace(CONTEXT_NOTE, "", 1).strip()
    return note, body[found.start() :].strip()


def message_parts(message) -> tuple[str, str]:
    content = getattr(message, "content", "")
    texts: list[str] = []
    reasons: list[str] = []
    if isinstance(content, str):
        texts.append(content)
    elif isinstance(content, list):
        for block in content:
            if isinstance(block, str):
                texts.append(block)
            elif isinstance(block, dict):
                kind = block.get("type")
                if kind in ("reasoning", "thinking"):
                    reasons.append(str(block.get("reasoning") or block.get("text") or ""))
                elif kind in (None, "text", "output_text"):
                    texts.append(str(block.get("text") or ""))
    extra = getattr(message, "additional_kwargs", None) or {}
    reasoning = extra.get("reasoning_content") or extra.get("reasoning")
    if isinstance(reasoning, str) and reasoning:
        reasons.append(reasoning)
    return "".join(texts), "".join(reasons)


def spoken_from_messages(messages) -> tuple[str, str]:
    answer = ""
    thoughts: list[str] = []
    for message in messages or []:
        if getattr(message, "type", "") not in ("ai", "assistant"):
            continue
        text, reasoning = message_parts(message)
        if reasoning.strip():
            thoughts.append(reasoning.strip())
        bit_answer, bit_thought = split_think(text)
        if bit_thought:
            thoughts.append(bit_thought)
        if bit_answer.strip():
            answer = bit_answer.strip()
    return answer, "\n\n".join(thoughts)


class LiveSpeech:
    """Keeps the text channel as one buffer so a full-snapshot chunk replaces a delta prefix."""

    def __init__(self):
        self.text_raw = ""
        self.reason_raw = ""

    def push_text(self, piece: str | None) -> None:
        if not piece:
            return
        if self.text_raw and piece.startswith(self.text_raw):
            self.text_raw = piece
        else:
            self.text_raw += piece

    def push_reasoning(self, piece: str | None) -> None:
        if not piece:
            return
        if self.reason_raw and piece.startswith(self.reason_raw):
            self.reason_raw = piece
        else:
            self.reason_raw += piece

    @property
    def answer(self) -> str:
        answer, _ = split_think(self.text_raw)
        return answer

    @property
    def thought(self) -> str:
        _, tagged = split_think(self.text_raw)
        parts = [bit for bit in (self.reason_raw.strip(), tagged) if bit]
        return "\n\n".join(parts)
