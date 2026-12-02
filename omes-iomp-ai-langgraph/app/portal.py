import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.context import current_platform, portal_headers
from app.errors import BusinessError

PATH_VAR = re.compile(r"\{([^{}]+)}")
SECRET = re.compile(
    r'(?i)"([^"]*(?:password|passwd|secret|token|apikey|accesskey)|[^"]*ak)"\s*:\s*"(?:\\.|[^"\\])*"'
)
WRITE_TOKENS = (
    "add", "set", "delete", "save", "bind", "mount", "relieve", "join", "jump", "remove",
    "enable", "disable", "generate", "write", "reset", "cancel", "register", "modify",
    "frozen", "start", "stop", "mkdir", "rename", "upload", "change", "download",
    "breakpoint", "invoke", "invalid", "settle", "complete", "read", "adjust", "reload",
    "assign", "compute", "send", "disconnect",
)
READ_PREFIX = re.compile(r"^(select|query|list|get|count|tree|type|status|preview|logs|reconcile)")
TZ = timezone(timedelta(hours=8))


class Endpoint:
    def __init__(self, method: str, path: str, summary: str, params: str, agent_id: str, tool_name: str):
        self.method = method
        self.path = path
        self.summary = summary
        self.params = params
        self.agent_id = agent_id
        self.tool_name = tool_name

    def describe(self) -> str:
        text = f"{self.summary}。{self.method} {self.path}。"
        if self.params:
            text += f"参数 {self.params}。"
        text += "path、query、body 是 JSON。路径变量放 path，查询参数放 query，请求体放 body，没有则省略。"
        if mutates(self.path):
            text += "会修改数据，仅当用户明确要求该操作时调用。"
        return text


def agent_of(path: str) -> str | None:
    if path.startswith("/equipRecordAlarm") or path == "/equip/alarmLevels":
        return "alarm-agent"
    if path.startswith("/equipHealth"):
        return "health-agent"
    if path.startswith("/inspection"):
        return "inspection-agent"
    if path.startswith("/workshop") or path.startswith("/gateway"):
        return "scene-agent"
    if path == "/expose/frontendConfig":
        return "ops-agent"
    if path.startswith("/mps") or path.startswith("/mo") or path.startswith("/flow") or path.startswith("/expose"):
        return "dispatch-agent"
    if path.startswith(("/line", "/tf", "/mat", "/BOM", "/mc", "/processes")):
        return "production-agent"
    if path.startswith(("/message", "/notify", "/sync", "/task", "/localFile")):
        return "ops-agent"
    if path.startswith(("/equip", "/device", "/devg", "/product")):
        return "device-agent"
    return None


def tool_name(method: str, path: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", path.replace("{", "").replace("}", "")).strip("_")
    name = f"{method.lower()}_{slug}"
    if len(name) <= 64:
        return name
    digest = hashlib.sha1(name.encode()).hexdigest()[:8]
    return name[:55].rstrip("_") + "_" + digest


def mutates(path: str) -> bool:
    last = path[path.rfind("/") + 1:].replace("{", "").replace("}", "").lower()
    if READ_PREFIX.match(last):
        return False
    return any(token in last for token in WRITE_TOKENS)


def fill(path: str, variables: dict | None) -> str:
    values = variables or {}

    def replace(match: re.Match) -> str:
        value = values.get(match.group(1))
        if value is None or str(value).strip() == "":
            raise BusinessError(f"缺少路径变量 {match.group(1)}")
        return quote(str(value).strip(), safe="")

    return PATH_VAR.sub(replace, path)


def redact(text: str | None) -> str:
    if not text:
        return ""
    return SECRET.sub(r'"\1":"***"', text)


def load_catalog(path: Path) -> list[Endpoint]:
    if not Path(path).is_file():
        raise BusinessError(f"缺少 portal-apis.tsv: {path}")
    endpoints: list[Endpoint] = []
    names: dict[str, Endpoint] = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) != 4:
            raise BusinessError(f"portal-apis.tsv 格式错误: {raw}")
        method, route, summary, params = (part.strip() for part in parts)
        agent_id = agent_of(route)
        if agent_id is None:
            raise BusinessError(f"接口没有对应的执行器: {route}")
        name = tool_name(method, route)
        endpoint = Endpoint(method, route, summary, params, agent_id, name)
        if name in names:
            raise BusinessError(f"工具名重复: {name}")
        names[name] = endpoint
        endpoints.append(endpoint)
    return endpoints


class PortalClient:
    def __init__(self, base_url: str):
        self.base_url = (base_url or "").rstrip("/")

    def get(self, path: str, query: dict | None = None) -> dict:
        return self._send("GET", path, query, None)

    def post(self, path: str, body=None, query: dict | None = None) -> dict:
        return self._send("POST", path, query, {} if body is None else body)

    def _send(self, method: str, path: str, query: dict | None, body) -> dict:
        url = self.base_url + path + _query(query)
        headers = dict(portal_headers.get())
        headers["Content-Type"] = "application/json"
        try:
            response = httpx.request(method, url, headers=headers, json=body if method != "GET" else None, timeout=30)
            response.raise_for_status()
            if not response.content:
                return {}
            return response.json()
        except Exception as ex:
            message = str(ex).strip() or ex.__class__.__name__
            raise RuntimeError(message) from ex


def call_endpoint(client: PortalClient, endpoint: Endpoint, path=None, query=None, body=None) -> str:
    try:
        route = fill(endpoint.path, _as_dict(path))
        actual_query = _as_dict(query)
        if endpoint.method == "GET":
            payload = client.get(route, actual_query)
        else:
            payload = client.post(route, _body(body), actual_query)
        return _render(payload)
    except Exception as ex:
        message = str(ex).strip() or ex.__class__.__name__
        return "调用失败: " + message


class PortalArgs(BaseModel):
    path: dict | None = Field(None, description="路径变量，没有则省略")
    query: dict | None = Field(None, description="查询参数，没有则省略")
    body: dict | str | None = Field(None, description="请求体 JSON，没有则省略")


def catalog_tools(client: PortalClient, endpoints: list[Endpoint]) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for endpoint in endpoints:
        grouped.setdefault(endpoint.agent_id, []).append(
            StructuredTool.from_function(
                _caller(client, endpoint),
                name=endpoint.tool_name,
                description=endpoint.describe(),
                args_schema=PortalArgs,
            )
        )
    return grouped


def _caller(client: PortalClient, endpoint: Endpoint):
    def run(path=None, query=None, body=None):
        return call_endpoint(client, endpoint, path, query, body)

    return run


def _render(payload) -> str:
    if payload is None:
        return "portal接口无响应"
    try:
        text = json.dumps(payload, ensure_ascii=False, default=str)
    except TypeError:
        text = str(payload)
    text = redact(text)
    if len(text) > 4000:
        return text[:4000] + "…(已截断)"
    return text


def _body(body):
    if body is None:
        return {}
    if isinstance(body, str):
        stripped = body.strip()
        if not stripped:
            return {}
        try:
            return json.loads(stripped)
        except json.JSONDecodeError as ex:
            raise BusinessError("body 不是 JSON") from ex
    return body


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _query(query: dict | None) -> str:
    if not query:
        return ""
    pairs = []
    for key, value in query.items():
        if key is None or value is None:
            continue
        text = str(value).strip()
        if text:
            pairs.append((str(key), text))
    if not pairs:
        return ""
    return "?" + urlencode(pairs)


def data_of(response: dict | None):
    if response is None:
        raise BusinessError("portal接口无响应")
    code = response.get("code")
    if not isinstance(code, (int, float)) or int(code) != 200:
        raise BusinessError(str(response.get("msg") or "portal接口调用失败"))
    return response.get("data")


def as_list(data) -> list:
    return list(data) if isinstance(data, list) else []


def brief(title: str, rows, limit: int, *keys: str) -> str:
    size = 0 if rows is None else len(rows)
    text = f"{title} {size} 条"
    if not rows or limit <= 0:
        return text
    shown = 0
    for row in rows:
        if shown >= limit:
            break
        if not isinstance(row, dict):
            continue
        line = _join(row, keys)
        if not line.strip():
            continue
        text += "\n- " + line
        shown += 1
    return text


def label(code, *labels: str) -> str:
    index = _as_int(code)
    if index is None or index < 0 or index >= len(labels):
        return "" if code is None else str(code)
    return labels[index]


def looks_like_equip_code(keyword: str | None) -> bool:
    if keyword is None or not keyword.strip():
        return False
    for char in keyword:
        if char.isspace() or "CJK" in unicodedata.name(char, ""):
            return False
    return True


def guarded(fn):
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as ex:
            message = str(ex).strip() or ex.__class__.__name__
            return "调用失败: " + message

    return wrapped


def summary_tools(client: PortalClient) -> dict[str, list]:
    return {
        "device-agent": [_fn(
            "device_data_summary",
            "查询设备台账和实时统计，返回总数、在线、离线、运行、停止、告警，以及当前页设备和附带的点检记录",
            _DeviceArgs,
            guarded(lambda **kwargs: _device_summary(client, **kwargs)),
        )],
        "alarm-agent": [_fn(
            "alarm_summary",
            "查询设备告警记录汇总，按时间范围返回告警条数",
            _AlarmArgs,
            guarded(lambda **kwargs: _alarm_summary(client, **kwargs)),
        )],
        "inspection-agent": [
            _fn(
                "inspection_work",
                "查询巡检任务和巡检计划，返回状态、场景、周期和执行人",
                _WorkArgs,
                guarded(lambda **kwargs: _inspection_work(client, **kwargs)),
            ),
            _fn(
                "inspection_query",
                "查询巡检记录并统计异常数量",
                _InspectArgs,
                guarded(lambda **kwargs: _inspection_query(client, **kwargs)),
            ),
        ],
        "scene-agent": [_fn(
            "scene_summary",
            "查询场景树和网关连接，返回场景名称、编号以及网关协议和连通状态",
            _SceneArgs,
            guarded(lambda **kwargs: _scene_summary(client, **kwargs)),
        )],
        "health-agent": [_fn(
            "health_summary",
            "按设备编号查询最新健康得分和等级；没有编号时只返回评分模板名称",
            _HealthArgs,
            guarded(lambda **kwargs: _health_summary(client, **kwargs)),
        )],
        "dispatch-agent": [_fn(
            "dispatch_summary",
            "查询主生产计划和生产订单的当前记录，不修改排程",
            _DispatchArgs,
            guarded(lambda **kwargs: _dispatch_summary(client, **kwargs)),
        )],
        "production-agent": [_fn(
            "production_summary",
            "查询产线、原料和BOM档案",
            _ProductionArgs,
            guarded(lambda **kwargs: _production_summary(client, **kwargs)),
        )],
        "ops-agent": [_fn(
            "ops_summary",
            "查询当前用户的站内消息、外部同步事务和定时任务",
            _OpsArgs,
            guarded(lambda **kwargs: _ops_summary(client, **kwargs)),
        )],
    }


def _fn(name: str, description: str, schema, fn):
    return StructuredTool.from_function(fn, name=name, description=description, args_schema=schema)


class _DeviceArgs(BaseModel):
    queryText: str | None = Field(None, description="用户原话。统计全部设备时不要把整句问题当成设备名")
    equipName: str | None = Field(None, description="设备名称。用户没有点名某台设备时留空")
    equipSn: str | None = Field(None, description="设备编码。用户没有点名某台设备时留空")
    days: int | None = Field(None, description="统计天数，范围1-30，默认7")
    pageSize: int | None = Field(None, description="分页大小，范围1-50，默认10")


class _AlarmArgs(BaseModel):
    queryText: str | None = Field(None, description="用户原始问题")
    sn: str | None = Field(None, description="设备编号，可选")
    days: int | None = Field(None, description="统计天数，范围1-30，默认7")
    pageSize: int | None = Field(None, description="分页大小，范围1-50，默认10")


class _WorkArgs(BaseModel):
    planName: str | None = Field(None, description="计划名称，可选")
    pageSize: int | None = Field(None, description="分页大小，默认8，范围1-20")


class _InspectArgs(BaseModel):
    days: int | None = Field(None, description="查询天数，默认 7")
    limit: int | None = Field(None, description="返回记录上限")
    taskId: str | None = Field(None, description="任务 ID，可选")
    equipName: str | None = Field(None, description="设备名称，可选")
    includeOnlyAbnormal: bool | None = Field(None, description="是否仅返回异常记录")


class _SceneArgs(BaseModel):
    workshopName: str | None = Field(None, description="场景名称或编号，可选")


class _HealthArgs(BaseModel):
    sn: str | None = Field(None, description="设备编号，可选")


class _DispatchArgs(BaseModel):
    queryText: str | None = Field(None, description="用户问题原文")
    pageSize: int | None = Field(None, description="分页大小，默认10，范围1-50")


class _ProductionArgs(BaseModel):
    keyword: str | None = Field(None, description="名称或编号，可选")
    pageSize: int | None = Field(None, description="分页大小，默认8，范围1-20")


class _OpsArgs(BaseModel):
    pageSize: int | None = Field(None, description="分页大小，默认8，范围1-20")


def _device_summary(client, queryText=None, equipName=None, equipSn=None, days=None, pageSize=None) -> str:
    filters = {"equipName": equipName, "equipSn": equipSn, "days": days, "pageSize": pageSize}
    keyword = _device_keyword(queryText, filters)
    size = _clamp(_int(filters, "pageSize", 10), 1, 50)
    span = _clamp(_int(filters, "days", 7), 1, 30)
    equips = _post_list(client, "/equip/selectByPage", _equip_query(keyword, size))
    realtime = _post_map(client, "/equip/countRealtime", _equip_query(keyword, size))
    records = _post_list(client, "/inspection/record/selectByPage", _inspect_query(keyword, size, span))
    summary = (
        f"设备实时：总数 {realtime.get('total', len(equips))}"
        f"，在线 {realtime.get('online', 0)}，离线 {realtime.get('offline', 0)}"
        f"，运行 {realtime.get('run', 0)}，停止 {realtime.get('stopped', 0)}，告警 {realtime.get('alarm', 0)}。\n"
        + brief("设备", equips, 8, "name", "selfCode", "onlineState", "runState", "alarmState")
        + "\n在线、运行、告警状态：1为是，0为否。\n"
        + brief("点检记录", records, 5, "equipName", "score", "recordTime")
    )
    return _result("device.data.summary", "设备数据汇总完成", {
        "queryText": queryText, "equipName": equipName, "equipSn": equipSn,
        "days": span, "pageSize": size, "summary": summary,
    })


def _alarm_summary(client, queryText=None, sn=None, days=None, pageSize=None) -> str:
    span = _clamp(7 if days is None else int(days), 1, 30)
    size = _clamp(10 if pageSize is None else int(pageSize), 1, 50)
    code = (sn or "").strip()
    if not code and looks_like_equip_code(_keyword(queryText)):
        code = _keyword(queryText)
    alarms = _post_list(client, "/equipRecordAlarm/selectByPage", _alarm_query(code, size, span))
    summary = (
        f"告警汇总：近 {span} 天 " + brief("告警", alarms, 8, "sn", "reason", "level", "state", "startTime")
        + "\n等级：0轻微，1一般，2严重，3故障。不要猜测根因。"
    )
    return _result("alarm.summary", "告警汇总完成", {"queryText": queryText, "sn": sn, "summary": summary})


def _inspection_work(client, planName=None, pageSize=None) -> str:
    size = _clamp(8 if pageSize is None else int(pageSize), 1, 20)
    keyword = (planName or "").strip()
    task_query = _page(size)
    plan_query = _page(size)
    if keyword:
        task_query["planName"] = keyword
        plan_query["name"] = keyword
    tasks = _post_list(client, "/inspection/task/selectByPage", task_query)
    plans = _post_list(client, "/inspection/plan/selectByPage", plan_query)
    return (
        brief("巡检任务", tasks, 8, "planName", "statusDesc", "status", "workshopName", "scheduledTime", "executorName")
        + "\n任务状态：0待执行，1执行中，2已完成，3已逾期。\n"
        + brief("巡检计划", plans, 8, "name", "cycleTypeDesc", "cycleType", "status", "templateName")
        + "\n计划周期：1每日，2每周，3每月。以上为查询结果，不能在这里派工或改计划。"
    )


def _inspection_query(client, days=None, limit=None, taskId=None, equipName=None, includeOnlyAbnormal=None) -> str:
    span = 7 if days is None or int(days) <= 0 else int(days)
    size = 50 if limit is None or int(limit) <= 0 else int(limit)
    end = datetime.now(TZ)
    start = end - timedelta(days=span)
    body = {"page": 1, "pageSize": size, "recordTimeStart": start.strftime("%Y-%m-%d %H:%M:%S")}
    if taskId:
        body["taskId"] = taskId
    if equipName:
        body["equipName"] = equipName
    records = _post_list(client, "/inspection/record/selectByPage", body)
    if includeOnlyAbnormal:
        records = [row for row in records if _abnormal(row)]
    return _result("inspection.query", "巡检记录查询完成", {
        "recordCount": len(records),
        "abnormalCount": sum(1 for row in records if _abnormal(row)),
        "taskId": taskId,
        "equipName": equipName,
    })


def _scene_summary(client, workshopName=None) -> str:
    scenes: list[str] = []
    _collect_scenes(data_of(client.get("/workshop/selectTree", {})), scenes)
    needle = (workshopName or "").strip()
    matched = scenes if not needle else [item for item in scenes if needle in item]
    gateways = _post_list(client, "/gateway/selectByPage", _page(20))
    text = f"场景节点 {len(matched)} 个"
    shown = 0
    for scene in matched:
        if shown >= 12:
            break
        text += "\n- " + scene
        shown += 1
    if len(matched) > shown:
        text += f"\n其余 {len(matched) - shown} 个未列出"
    text += "\n" + brief("网关", gateways, 8, "serverName", "protocol", "enabled", "linkState")
    text += "\nenabled=true 表示连接已启用。linkState：up 已连通，down 连不上，pending 尚未得到第一次通信结果。"
    return text


def _health_summary(client, sn=None) -> str:
    code = (sn or "").strip()
    if not code:
        templates = as_list(data_of(client.get("/equipHealth/listTemplates", {})))
        return brief("健康评分模板", templates, 8, "name") + "\n未提供设备编号，不能查询单台得分。"
    data = data_of(client.get("/equipHealth/getLatestBySn", {"sn": code}))
    if not isinstance(data, dict) or not data:
        return f"没有查到设备 {code} 的健康评分。"
    level = str(data.get("healthLevelDesc") or "").strip() or label(data.get("healthLevel"), "健康", "关注", "预警", "故障")
    return (
        f"设备 {_text(data, 'sn')} 得分 {_text(data, 'score')}，等级 {level}"
        f"，告警次数 {_text(data, 'alarmCount')}，统计时间 {_text(data, 'statTime')}"
    )


def _dispatch_summary(client, queryText=None, pageSize=None) -> str:
    keyword = _keyword(queryText)
    size = _clamp(10 if pageSize is None else int(pageSize), 1, 50)
    mps_query = {"page": 1, "pageSize": size, "queryMO": True}
    mo_query = {"page": 1, "pageSize": size, "queryDetail": False}
    if keyword:
        mps_query["moCode"] = keyword
        mps_query["productName"] = keyword
        mo_query["selfCode"] = keyword
        mo_query["productName"] = keyword
    mps = _post_list(client, "/mps/selectByPage", mps_query)
    orders = _post_list(client, "/mo/selectByPage", mo_query)
    return (
        brief("MPS", mps, 8, "moCode", "productName", "line", "status", "sequence")
        + "\n" + brief("生产订单", orders, 8, "selfCode", "productName", "lineName", "statusDesc", "status", "surplus")
        + "\n订单状态：0待投产，1部分投产，2投产完成，3生产完成，4已取消。以上为查询结果，不能在这里改排程。"
    )


def _production_summary(client, keyword=None, pageSize=None) -> str:
    size = _clamp(8 if pageSize is None else int(pageSize), 1, 20)
    lines = _post_list(client, "/line/selectByPage", _named(keyword, size))
    materials = _post_list(client, "/mat/selectByPage", _named(keyword, size))
    boms = _post_list(client, "/BOM/selectByPage", _named(keyword, size))
    return (
        brief("产线", lines, 8, "name", "selfCode", "productName", "materialName", "versionNo")
        + "\n" + brief("原料", materials, 8, "name", "selfCode", "classifyCode")
        + "\n" + brief("BOM", boms, 8, "name", "selfCode", "typeDesc", "classifyCode")
        + "\n以上为档案查询，不能在这里下载工艺或改配方。"
    )


def _ops_summary(client, pageSize=None) -> str:
    size = _clamp(8 if pageSize is None else int(pageSize), 1, 20)
    messages = _page(size)
    messages["platform"] = current_platform()
    messages["limitCurrentUser"] = True
    message_rows = _post_list(client, "/message/selectByPage", messages)
    sync_rows = _post_list(client, "/sync/selectByPage", _page(size))
    task_rows = _post_list(client, "/task/selectByPage", _page(size))
    return (
        brief("站内消息", message_rows, 8, "title", "type", "readStatus", "createdTime")
        + "\n消息 type：0普通，1告警。readStatus：0未读，1已读。\n"
        + brief("同步事务", sync_rows, 8, "syncTx", "status", "createdTime")
        + "\n" + brief("定时任务", task_rows, 8, "name", "type", "cron", "status", "statusDesc")
        + "\n定时任务 status：0停止，1运行。以上为查询结果，不能在这里启停任务或重入同步。"
    )


def _result(name: str, message: str, data: dict) -> str:
    return json.dumps(
        {"toolName": name, "success": True, "message": message, "data": data},
        ensure_ascii=False,
    )


def _post_list(client: PortalClient, path: str, body: dict) -> list:
    return as_list(data_of(client.post(path, body)))


def _post_map(client: PortalClient, path: str, body: dict) -> dict:
    data = data_of(client.post(path, body))
    return dict(data) if isinstance(data, dict) else {}


def _equip_query(keyword: str, page_size: int) -> dict:
    payload = {"page": 1, "pageSize": page_size, "needRealtime": True}
    if keyword:
        payload["selfCode" if looks_like_equip_code(keyword) else "name"] = keyword
    return payload


def _inspect_query(keyword: str, page_size: int, days: int) -> dict:
    end = datetime.now(TZ)
    start = end - timedelta(days=max(1, days))
    payload = {
        "page": 1,
        "pageSize": page_size,
        "recordTimeStart": start.strftime("%Y-%m-%d %H:%M:%S"),
        "recordTimeEnd": end.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if keyword:
        payload["equipName"] = keyword
    return payload


def _alarm_query(sn: str, page_size: int, days: int) -> dict:
    end = datetime.now(TZ)
    start = end - timedelta(days=max(1, days))
    payload = {
        "page": 1,
        "pageSize": page_size,
        "startDate": start.strftime("%Y-%m-%d %H:%M:%S"),
        "endDate": end.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if sn:
        payload["sn"] = sn
    return payload


def _named(keyword: str | None, page_size: int) -> dict:
    payload = _page(page_size)
    text = (keyword or "").strip()
    if not text:
        return payload
    payload["selfCode" if looks_like_equip_code(text) else "name"] = text
    return payload


def _page(page_size: int) -> dict:
    return {"page": 1, "pageSize": page_size}


def _device_keyword(query_text, filters: dict) -> str:
    named = _first(_text(filters, "equipName"), _text(filters, "equipSn"))
    if named:
        return named
    text = _keyword(query_text)
    return text if looks_like_equip_code(text) else ""


def _keyword(query_text) -> str:
    if query_text is None:
        return ""
    compact = re.sub(r"\s+", " ", str(query_text)).strip()
    return compact[:32]


def _collect_scenes(node, out: list[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _collect_scenes(item, out)
        return
    if not isinstance(node, dict):
        return
    name = _text(node, "name")
    code = _text(node, "selfCode")
    if name or code:
        out.append(f"{name} {code}".strip())
    _collect_scenes(node.get("children"), out)


def _abnormal(record) -> bool:
    if not isinstance(record, dict):
        return False
    for item in record.get("items") or []:
        if isinstance(item, dict) and item.get("result") == 1:
            return True
    return False


def _join(row: dict, keys) -> str:
    parts = []
    for key in keys:
        value = row.get(key)
        if value is None or isinstance(value, (dict, list)):
            continue
        text = re.sub(r"\s+", " ", str(value)).strip()
        if not text:
            continue
        parts.append(f"{key}={text[:80]}")
    return "，".join(parts)


def _text(row, key: str) -> str:
    if not isinstance(row, dict):
        return ""
    value = row.get(key)
    return "" if value is None else str(value).strip()


def _first(*values: str) -> str:
    for value in values:
        if value:
            return value
    return ""


def _int(filters: dict, key: str, default: int) -> int:
    value = _as_int(None if filters is None else filters.get(key))
    return default if value is None else value


def _as_int(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))
