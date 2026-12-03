from pathlib import Path

from app.portal import (
    READ_PREFIX,
    WRITE_TOKENS,
    PortalClient,
    _alarm_summary,
    _inspection_query,
    agent_of,
    brief,
    catalog_tools,
    data_of,
    fill,
    load_catalog,
    looks_like_equip_code,
    mutates,
    redact,
    tool_name,
)

TSV = Path(__file__).resolve().parents[1] / "portal-apis.tsv"


def test_catalog_routes():
    endpoints = load_catalog(TSV)
    assert endpoints
    names = [item.tool_name for item in endpoints]
    assert len(names) == len(set(names))
    assert all(len(name) <= 64 for name in names)
    by_path = {item.path: item.agent_id for item in endpoints}
    assert by_path["/equip/selectById"] == "device-agent"
    assert by_path["/equip/alarmLevels"] == "alarm-agent"
    assert by_path["/equipHealth/getLatestBySn"] == "health-agent"
    assert by_path["/inspection/task/selectByPage"] == "inspection-agent"
    assert by_path["/workshop/selectTree"] == "scene-agent"
    assert by_path["/mo/selectByPage"] == "dispatch-agent"
    assert by_path["/BOM/selectById"] == "production-agent"
    assert "/message/selectByPage" not in by_path
    assert "/notify/selectByPage" not in by_path
    assert "/sync/selectByPage" not in by_path
    assert "/task/selectByPage" not in by_path
    assert "/localFile/list" not in by_path
    assert "/expose/frontendConfig" not in by_path
    assert agent_of("/message/selectByPage") is None


def test_catalog_tools_leave_writes_off_the_agents():
    assert READ_PREFIX.match("selectByPage")
    assert READ_PREFIX.match("countMerging")
    assert "delete" in WRITE_TOKENS
    assert "assign" in WRITE_TOKENS
    assert mutates("/equip/selectByPage") is False
    assert mutates("/equipRecordAlarm/countMerging") is False
    assert mutates("/workshop/selectAssign") is False
    assert mutates("/equip/delete") is True
    assert mutates("/inspection/task/assign") is True
    assert mutates("/gateway/start") is True
    assert mutates("/flow/mps") is True
    assert mutates("/processes/execution/simulate/signals") is True
    assert mutates("/processes/execution/simulate/tick") is True
    assert mutates("/processes/execution/simulate/status") is False
    endpoints = load_catalog(TSV)
    names = {
        tool.name
        for tools in catalog_tools(PortalClient("http://127.0.0.1"), endpoints).values()
        for tool in tools
    }
    collect_pages = {"/equip/collect/selectByPage", "/workshop/collect/selectByPage"}
    for endpoint in endpoints:
        if mutates(endpoint.path) or endpoint.path in collect_pages:
            assert endpoint.tool_name not in names
        else:
            assert endpoint.tool_name in names
    assert tool_name("POST", "/equip/collect/selectByPage") not in names
    assert tool_name("POST", "/workshop/collect/selectByPage") not in names
    assert "post_equip_delete" not in names
    assert "get_equip_selectById" in names


def test_summary_names_this_page_and_the_reported_total():
    page = {
        "code": 200,
        "data": [{"sn": "EQ-1", "reason": "过温", "level": 1, "state": 0, "startTime": "t"}],
        "pagination": {"total": 80},
    }
    assert data_of(page) == page["data"]
    text = _alarm_summary(_Portal(page), days=7, pageSize=10)
    assert "本页 1 条，共 80 条" in text
    bare = _alarm_summary(_Portal({"code": 200, "data": page["data"]}), days=7)
    assert "本页 1 条" in bare
    assert "共 " not in bare
    found = _inspection_query(_Portal({
        "code": 200,
        "data": [{"equipName": "泵", "score": 1, "recordTime": "t", "items": []}],
        "pagination": {"total": 12},
    }), days=7, limit=50)
    assert "本页 1 条，共 12 条" in found
    missing = _inspection_query(_Portal({
        "code": 200,
        "data": [{"equipName": "泵", "score": 1, "recordTime": "t", "items": []}],
    }), days=7)
    assert "本页 1 条" in missing
    assert "共 " not in missing


class _Portal:
    def __init__(self, payload):
        self.payload = payload

    def post(self, path, body=None, query=None):
        return self.payload


def test_tool_shape():
    assert tool_name("GET", "/equip/selectById") == "get_equip_selectById"
    assert mutates("/equip/selectByPage") is False
    assert mutates("/equip/delete") is True
    assert fill("/equip/{id}/read", {"id": "a b"}) == "/equip/a%20b/read"
    assert redact('{"password":"secret","name":"pump"}') == '{"password":"***","name":"pump"}'
    assert agent_of("/ucenter/user") is None


def test_rows_and_code_shape():
    text = brief("设备", [{"name": "泵", "selfCode": "P1"}, "skip"], 8, "name", "selfCode")
    assert text.startswith("设备 2 条")
    assert "name=泵，selfCode=P1" in text
    assert looks_like_equip_code("EQ-01")
    assert not looks_like_equip_code("一号泵")
    assert not looks_like_equip_code("EQ 01")
