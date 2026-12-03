import json
from contextvars import ContextVar
from urllib.parse import unquote

portal_headers: ContextVar[dict] = ContextVar("portal_headers", default={})
operator_id: ContextVar[str] = ContextVar("operator_id", default="")


def capture_headers(headers) -> dict:
    forwarded = {}
    for name in ("authorization", "token", "access-token", "era-token"):
        value = headers.get(name)
        if value and str(value).strip():
            forwarded[name] = str(value).strip()
    for name, value in headers.items():
        if name.lower().startswith("x-") and name.lower() not in forwarded:
            forwarded[name] = value
    return forwarded


def operator_from_header(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    try:
        payload = json.loads(unquote(str(value).strip()))
        user = payload.get("userInfo") or {}
        ident = str(user.get("id") or "").strip()
        return ident or None
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None


def current_operator() -> str:
    from app.errors import BusinessError

    value = str(operator_id.get() or "").strip()
    if not value:
        raise BusinessError("请先登录")
    return value


def current_platform() -> str:
    for name, value in portal_headers.get().items():
        if name.lower() == "x-era-platform" and str(value).strip():
            return str(value).strip()
    return "mes-edge"


def push(headers, operator: str | None):
    return (
        portal_headers.set(capture_headers(headers)),
        operator_id.set(str(operator or "").strip()),
    )


def pop(tokens) -> None:
    portal_headers.reset(tokens[0])
    operator_id.reset(tokens[1])
