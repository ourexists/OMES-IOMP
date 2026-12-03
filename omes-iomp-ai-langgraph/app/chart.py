"""Build an ECharts option from numbers the agent already looked up."""

import json
import math
import uuid
from contextvars import ContextVar
from typing import Literal

import pandas as pd
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

# The tool runs in a copied context on another thread. A ContextVar write there
# never comes back, so the chart itself lives in this dict and the turn id is
# only read from the copied context.
_turn: ContextVar[str] = ContextVar("ai_chart_turn", default="")
_charts: dict[str, list[dict]] = {}
_KINDS = {"bar", "line", "pie"}


def reset_charts() -> None:
    previous = _turn.get()
    if previous:
        _charts.pop(previous, None)
    turn = uuid.uuid4().hex
    _turn.set(turn)
    _charts[turn] = []


def take_charts() -> list[dict]:
    return list(_charts.pop(_turn.get(), []))


def _stash(option: dict) -> None:
    turn = _turn.get()
    if not turn:
        turn = uuid.uuid4().hex
        _turn.set(turn)
    _charts.setdefault(turn, []).append({"option": option})


def append_charts(answer: str) -> str:
    blocks = []
    for item in take_charts():
        body = json.dumps(item["option"], ensure_ascii=False)
        blocks.append(f"```echarts\n{body}\n```")
    if not blocks:
        return answer
    extra = "\n\n".join(blocks)
    return f"{answer}\n\n{extra}".strip() if answer else extra


class ChartSpec(BaseModel):
    title: str = "图表"
    labels: list[str]
    values: list[float]
    kind: Literal["bar", "line", "pie"] = "bar"

    @field_validator("title")
    @classmethod
    def short_title(cls, value: str) -> str:
        return (value or "图表").strip()[:40] or "图表"

    @field_validator("labels")
    @classmethod
    def short_labels(cls, value: list[str]) -> list[str]:
        names = [(item or "-").strip()[:32] or "-" for item in value]
        if not 1 <= len(names) <= 24:
            raise ValueError("需要 1 到 24 个分类")
        return names

    @model_validator(mode="after")
    def aligned(self):
        if len(self.labels) != len(self.values):
            raise ValueError("分类和数值要一一对应")
        if any(not math.isfinite(number) for number in self.values):
            raise ValueError("数值必须是数字")
        if self.kind == "pie" and any(number <= 0 for number in self.values):
            raise ValueError("饼图的数值要大于 0")
        return self


class _ChartArgs(BaseModel):
    title: str = Field(description="图表标题")
    labels: list[str] = Field(description="分类名称，与数值一一对应")
    values: list[float] = Field(description="查到的数值，与分类一一对应，不要编造")
    kind: str = Field("bar", description="bar 柱状、line 折线、pie 饼图")


def chart_file(title: str, labels: list[str], values: list[float], kind: str = "bar") -> str:
    from app.toolkits.chart import generate_echarts

    option = generate_echarts(title, labels, values, kind)
    _stash(option)
    series = (option.get("series") or [{}])[0]
    return json.dumps({
        "toolName": "chart.file",
        "success": True,
        "message": "图已附在回答中",
        "data": {"kind": series.get("type") or "bar", "points": len(series.get("data") or [])},
    }, ensure_ascii=False)


def chart_tool() -> StructuredTool:
    return StructuredTool.from_function(
        chart_file,
        name="chart_file",
        description="用已经查到的数字生成 ECharts 图表。用户要求柱状图、折线图或饼图时调用，数值必须来自工具结果。",
        args_schema=_ChartArgs,
    )


def render_chart(title: str, labels: list[str], values: list[float], kind: str = "bar") -> dict:
    return option_of(_spec(title, labels, values, kind))


def _spec(title: str, labels: list[str], values: list[float], kind: str) -> ChartSpec:
    actual = (kind or "bar").strip().lower() or "bar"
    if actual not in _KINDS:
        raise ValueError("图表只支持 bar、line、pie")
    try:
        return ChartSpec.model_validate({
            "title": title,
            "labels": labels,
            "values": values,
            "kind": actual,
        })
    except ValidationError as error:
        raise ValueError(_error_text(error)) from error


def _error_text(error: ValidationError) -> str:
    message = error.errors()[0]["msg"]
    prefix = "Value error, "
    return message[len(prefix):] if message.startswith(prefix) else message


def option_of(spec: ChartSpec) -> dict:
    frame = pd.DataFrame({"name": spec.labels, "value": spec.values})
    title = {"text": spec.title, "left": "center"}
    if spec.kind == "pie":
        return {
            "title": title,
            "tooltip": {"trigger": "item"},
            "series": [{
                "type": "pie",
                "radius": "62%",
                "data": frame.to_dict(orient="records"),
            }],
        }
    return {
        "title": title,
        "tooltip": {"trigger": "axis"},
        "xAxis": {"type": "category", "data": frame["name"].tolist()},
        "yAxis": {"type": "value"},
        "series": [{"type": spec.kind, "data": frame["value"].tolist()}],
    }
