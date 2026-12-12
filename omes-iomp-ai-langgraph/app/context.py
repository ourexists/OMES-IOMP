import json
from contextvars import ContextVar
from urllib.parse import unquote

from app.errors import BusinessError

portal_headers: ContextVar[dict] = ContextVar("portal_headers", default={})
operator_id: ContextVar[str] = ContextVar("operator_id", default="")
tenant_id: ContextVar[str] = ContextVar("tenant_id", default="")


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


def era_identity(value: str | None) -> tuple[str | None, list[str]]:
    """Operator id and the keys of tenantInfoMap. A bad header is not a login."""
    if value is None or not str(value).strip():
        return None, []
    try:
        payload = json.loads(unquote(str(value).strip()))
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None, []
    if not isinstance(payload, dict):
        return None, []
    user = payload.get("userInfo") or {}
    ident = str(user.get("id") or "").strip() if isinstance(user, dict) else ""
    raw_map = payload.get("tenantInfoMap") or {}
    keys = []
    if isinstance(raw_map, dict):
        keys = [str(key).strip() for key in raw_map if str(key).strip()]
    return (ident or None), keys


def operator_from_header(value: str | None) -> str | None:
    operator, _keys = era_identity(value)
    return operator


def resolve_tenant(keys: list[str], header: str | None) -> str:
    """x-route-tenant must be a key of tenantInfoMap. One tenant can be implied."""
    chosen = str(header or "").strip()
    known = set(keys)
    if chosen:
        if chosen not in known:
            raise BusinessError("无权访问该租户")
        return chosen
    if len(keys) == 1:
        return keys[0]
    if len(keys) > 1:
        raise BusinessError("请选择租户")
    return ""


def current_operator() -> str:
    value = str(operator_id.get() or "").strip()
    if not value:
        raise BusinessError("请先登录")
    return value


def current_tenant() -> str:
    value = str(tenant_id.get() or "").strip()
    if not value:
        raise BusinessError("缺少租户")
    return value


def current_platform() -> str:
    for name, value in portal_headers.get().items():
        if name.lower() == "x-era-platform" and str(value).strip():
            return str(value).strip()
    return "mes-edge"


def _header(headers, name: str) -> str | None:
    if headers is None:
        return None
    value = headers.get(name)
    if value and str(value).strip():
        return str(value)
    target = name.lower()
    try:
        pairs = headers.items()
    except AttributeError:
        return None
    for key, item in pairs:
        if str(key).lower() == target and str(item or "").strip():
            return str(item)
    return None


def bind_request(headers):
    """Login comes from the user header. The internal service key is not a user."""
    operator, keys = era_identity(_header(headers, "x-route-era-user"))
    tenant = resolve_tenant(keys, _header(headers, "x-route-tenant"))
    return push(headers, operator, tenant)


def push(headers, operator: str | None, tenant: str | None = None):
    return (
        portal_headers.set(capture_headers(headers)),
        operator_id.set(str(operator or "").strip()),
        tenant_id.set(str(tenant or "").strip()),
    )


def pop(tokens) -> None:
    portal_headers.reset(tokens[0])
    operator_id.reset(tokens[1])
    tenant_id.reset(tokens[2])
