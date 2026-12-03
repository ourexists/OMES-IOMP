def __getattr__(name):
    if name in ("ChatService", "FILE_TEXT_LIMIT"):
        from app.chat.service import FILE_TEXT_LIMIT, ChatService

        return ChatService if name == "ChatService" else FILE_TEXT_LIMIT
    raise AttributeError(name)
