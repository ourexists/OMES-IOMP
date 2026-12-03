import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.chart import append_charts, chart_file, render_chart, reset_charts
from app.config import Settings
from app.agents import Orchestrator
from app.knowledge import KnowledgeBase
from app.portal import PortalClient


def test_bar_chart_is_an_echarts_option():
    option = render_chart("在线设备", ["泵", "A&B"], [3, -1], "bar")
    assert option["title"]["text"] == "在线设备"
    assert option["xAxis"]["data"] == ["泵", "A&B"]
    assert option["series"] == [{"type": "bar", "data": [3.0, -1.0]}]


def test_labels_keep_device_codes():
    code = "EQ-" + "A" * 28
    assert render_chart("在线", [code], [1], "bar")["xAxis"]["data"] == [code]
    assert render_chart("在线", ["B" * 33], [1], "bar")["xAxis"]["data"] == ["B" * 32]
    with pytest.raises(ValueError, match="24"):
        render_chart("在线", ["x"] * 25, [1] * 25, "bar")


def test_pie_rejects_non_positive_values():
    with pytest.raises(ValueError, match="大于 0"):
        render_chart("在线", ["泵"], [0], "pie")
    with pytest.raises(ValueError, match="一一对应"):
        render_chart("在线", ["泵"], [1, 2], "bar")


def test_chart_file_is_appended_to_the_answer():
    reset_charts()
    try:
        saved = chart_file("在线", ["泵"], [3], "pie")
        assert "图已附在回答中" in saved
        answer = append_charts("如图")
        assert answer.startswith("如图\n\n```echarts\n")
        body = answer.split("```echarts\n", 1)[1].split("\n```", 1)[0]
        option = json.loads(body)
        assert option["series"][0]["type"] == "pie"
        assert option["series"][0]["data"] == [{"name": "泵", "value": 3.0}]
        assert append_charts("没有图") == "没有图"
    finally:
        reset_charts()


def test_chart_file_is_visible_after_the_tool_thread():
    reset_charts()
    try:
        context = copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(context.run, chart_file, "在线", ["泵"], [3], "bar").result()
        answer = append_charts("如图")
        assert "```echarts\n" in answer
        assert "泵" in answer
    finally:
        reset_charts()


def test_agent_answer_carries_the_chart_file(tmp_path):
    class DrawingAgent:
        def stream(self, state, stream_mode=None):
            chart_file("在线", ["泵", "阀"], [3, 1], "line")
            yield AIMessage(content="如图")

        def invoke(self, state):
            return {"messages": list(state["messages"]) + [AIMessage(content="如图")]}

    settings = Settings(
        vector_provider="memory",
        base_url="http://127.0.0.1:9/v1",
        internal_key="",
        session_db=tmp_path / "sessions.db",
    )
    orchestrator = Orchestrator(
        object(),
        PortalClient("http://127.0.0.1:9"),
        KnowledgeBase(settings),
        settings.portal_tsv,
        react_factory=lambda model, tools, prompt: DrawingAgent(),
    )
    events = list(orchestrator.events([HumanMessage(content="画成折线图")], "device-agent"))
    answer = events[-1][1].final_answer
    assert answer.startswith("如图")
    assert "```echarts\n" in answer
    assert '"泵"' in answer
