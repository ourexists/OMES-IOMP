import json
import zipfile
from datetime import datetime

from fastapi.testclient import TestClient

from app.analysis import history_text, is_alarm_analysis, open_download, run
from app.config import Settings
from tests.support import isolated_settings
from app.errors import BusinessError
from app.main import create_app
from app.chat.sessions import SessionStore


class Portal:
    def __init__(self):
        self.bodies = []

    def post(self, path, body=None, query=None):
        self.bodies.append(body)
        return {"code": 200, "data": [
            {"sn": "EQ-1", "level": 2, "reason": "过温", "startTime": "2026-12-01 08:00:00", "state": 1},
            {"sn": "EQ-1", "level": 1, "reason": "抖动", "startTime": "2026-12-02 08:00:00", "state": 1},
            {"sn": "EQ-2", "level": 0, "reason": "离线", "startTime": "2026-12-02 09:00:00", "state": 0},
        ]}


def test_device_questions_stay_out_of_analysis():
    assert not is_alarm_analysis("某设备现在在线吗", None)
    assert not is_alarm_analysis("最近有哪些告警", None)
    assert is_alarm_analysis("近 30 天告警，画柱状图并出 Excel", None)
    assert is_alarm_analysis("近 7 天告警画成图", None)
    assert not is_alarm_analysis("分析这台设备的告警原因", None)


def test_alarm_page_becomes_blocks_and_a_private_workbook(tmp_path):
    store = SessionStore(isolated_settings(tmp_path).ai_postgres_uri)
    session_id = store.create_session("告警", "u1")
    portal = Portal()
    outcome = run(portal, store, session_id, "u1", "近 30 天告警，画柱状图并出 Excel")
    assert portal.bodies[0]["pageSize"] == 50
    start = datetime.strptime(portal.bodies[0]["startDate"], "%Y-%m-%d %H:%M:%S")
    assert (datetime.now() - start).days >= 29
    assert "当前页共 3 条，最多 50 条" in outcome.final_answer
    assert "涉及 2 台设备" in outcome.final_answer
    kinds = [block["type"] for block in outcome.blocks]
    assert kinds == ["progress", "markdown", "metric", "table", "chart", "file"]
    assert outcome.blocks[2]["items"][0] == {"label": "告警条数", "value": 3}
    assert outcome.blocks[3]["rows"][0] == ["EQ-1", 2]
    assert "```echarts" in outcome.final_answer
    saved = store.analysis_of(session_id)
    assert is_alarm_analysis("改成近 7 天", saved)
    assert is_alarm_analysis("只看 A 站点", saved)
    assert not is_alarm_analysis("导出设备台账", saved)
    assert not is_alarm_analysis("只看网关", saved)
    assert not is_alarm_analysis("某设备现在在线吗", saved)
    assert history_text(outcome.final_answer) == "近 30 天内当前页共 3 条，最多 50 条，涉及 2 台设备。按设备编号统计。"
    file_id = outcome.blocks[5]["fileId"]
    path, name = open_download(store, file_id, "u1")
    assert name == "设备告警分析.xlsx"
    assert zipfile.ZipFile(path).namelist()
    try:
        open_download(store, file_id, "u2")
        raise AssertionError("another operator should not see the file")
    except BusinessError as ex:
        assert str(ex) == "文件不存在"

    run(portal, store, session_id, "u1", "改成近 7 天")
    follow = datetime.strptime(portal.bodies[1]["startDate"], "%Y-%m-%d %H:%M:%S")
    assert 6 <= (datetime.now() - follow).days <= 8

    site = run(portal, store, session_id, "u1", "只看 A 站点")
    assert "没有站点字段" in site.final_answer
    assert "sn" not in portal.bodies[2]

    assert store.delete_session(session_id)
    assert not path.exists()


def test_alarm_page_reports_the_portal_total(tmp_path):
    rows = [
        {"sn": f"EQ-{index:02d}", "level": 1, "reason": "过温", "startTime": "2026-12-01 08:00:00", "state": 1}
        for index in range(50)
    ]

    class Counted(Portal):
        def post(self, path, body=None, query=None):
            self.bodies.append(body)
            return {"code": 200, "data": rows, "pagination": {"total": 200}}

    store = SessionStore(isolated_settings(tmp_path).ai_postgres_uri)
    session_id = store.create_session("告警", "u1")
    portal = Counted()
    outcome = run(portal, store, session_id, "u1", "近 7 天告警画成图")
    assert len(portal.bodies) == 1
    assert portal.bodies[0]["pageSize"] == 50
    assert "近 7 天内本页 50 条，共 200 条，最多 50 条" in outcome.final_answer
    assert outcome.blocks[2]["items"][0] == {"label": "告警条数", "value": 50}
    assert {"label": "合计", "value": 200} in outcome.blocks[2]["items"]
    assert len(outcome.blocks[3]["rows"]) == 50


def test_table_keeps_the_page_and_the_chart_keeps_24(tmp_path):
    rows = [
        {"sn": f"EQ-{index:02d}", "level": 1, "reason": "过温", "startTime": "2026-12-01 08:00:00", "state": 1}
        for index in range(25)
    ]
    rows.append({"sn": "EQ-00", "level": 1, "reason": "过温", "startTime": "2026-12-01 09:00:00", "state": 1})

    class Wide(Portal):
        def post(self, path, body=None, query=None):
            self.bodies.append(body)
            return {"code": 200, "data": rows}

    store = SessionStore(isolated_settings(tmp_path).ai_postgres_uri)
    session_id = store.create_session("告警", "u1")
    outcome = run(Wide(), store, session_id, "u1", "近 7 天告警画成图")
    assert len(outcome.blocks[3]["rows"]) == 25
    assert outcome.blocks[3]["rows"][0][0] == "EQ-00"
    assert "当前页" in outcome.final_answer
    assert "只画了次数最多的 24 个" in outcome.final_answer
    body = outcome.final_answer.split("```echarts\n", 1)[1].split("\n```", 1)[0]
    assert len(json.loads(body)["series"][0]["data"]) == 24


def test_download_route_uses_the_operator(tmp_path):
    store = SessionStore(isolated_settings(tmp_path).ai_postgres_uri)
    session_id = store.create_session("告警", "u1")
    outcome = run(Portal(), store, session_id, "u1", "统计近30天报警并导出 Excel")

    class Chat:
        def open_file(self, file_id):
            from app.context import current_operator
            return open_download(store, file_id, current_operator())

    settings = Settings(internal_key="test-key", vector_provider="memory")
    client = TestClient(create_app(settings, Chat(), object()))
    file_id = outcome.blocks[-1]["fileId"]
    url = f"/inspection/ai/files/{file_id}/download"
    user = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u1"}})}
    other = {"x-omes-internal-key": "test-key", "x-route-era-user": json.dumps({"userInfo": {"id": "u2"}})}
    denied = client.get(url, headers=other)
    assert denied.json()["msg"] == "文件不存在"
    locked = client.get(url, headers={"x-omes-internal-key": "test-key"})
    assert locked.json()["msg"] == "请先登录"
    saved = client.get(url, headers=user)
    assert saved.status_code == 200
    assert saved.content[:2] == b"PK"
