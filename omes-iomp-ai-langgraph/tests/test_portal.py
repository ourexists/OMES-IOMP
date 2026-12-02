from pathlib import Path

from app.portal import (
    agent_of,
    brief,
    fill,
    load_catalog,
    looks_like_equip_code,
    mutates,
    redact,
    tool_name,
)

TSV = Path(__file__).resolve().parents[2] / "omes-iomp-ai" / "src" / "main" / "resources" / "portal-apis.tsv"


def test_catalog_matches_java_routing():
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
    assert by_path["/message/selectByPage"] == "ops-agent"
    assert by_path["/expose/frontendConfig"] == "ops-agent"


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
