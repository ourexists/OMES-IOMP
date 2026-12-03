"""Alarm totals from the portal page. Numbers come from those rows, not from the model.

shortcut: one alarm page, 50 rows. Site totals and model-written SQL wait for the read-only views.
"""

import json
import re
import uuid
from pathlib import Path

from app.agents.graph import Outcome
from app.chat.sessions import SessionStore
from app.errors import BusinessError
from app.portal import _alarm_query, _page_phrase, _page_total, data_of, looks_like_equip_code
from app.toolkits import invoke_tools
from app.toolkits.analyze import analyze_data, detect_anomaly
from app.toolkits.chart import generate_echarts

PAGE = 50
_ALARM = ("告警", "报警")
_ENTRY = ("图", "柱状", "折线", "饼", "统计", "趋势", "排名", "导出")
_LEAVE = ("场景", "网关", "台账", "工艺", "计划")
_DETAIL = ("原因", "这条", "记录", "处理")
_DAY = re.compile(r"(?:近|最近)\s*(\d+)\s*天|(?:改成|改为)\s*(\d+)\s*天|(\d+)\s*天")
_EXCEL = re.compile(r"excel|xlsx|导出", re.I)
_PDF = re.compile(r"pdf", re.I)
_WORD = re.compile(r"docx|\bword\b", re.I)
_PPT = re.compile(r"pptx|\bppt\b", re.I)
_PNG = re.compile(r"png|图片", re.I)
_FILE_TOOLS = {
    "pdf": "generate_pdf",
    "docx": "generate_word",
    "pptx": "generate_ppt",
}
_SN = re.compile(r"(?:设备|编号|只看)\s*([A-Za-z0-9][A-Za-z0-9_-]{1,31})")
_FENCE = re.compile(r"```(?:echarts|omes-blocks)\s*\n[\s\S]*?```")
_LEVELS = {"0": "轻微", "1": "一般", "2": "严重", "3": "故障"}


def is_alarm_analysis(text: str | None, context: dict | None) -> bool:
    raw = text or ""
    if any(word in raw for word in _LEAVE) or any(word in raw for word in _DETAIL):
        return False
    if ("知识库" in raw or "入库" in raw) and not _wants_picture(raw) and not _wants_file(raw):
        return False
    if any(word in raw for word in _ALARM) and (_entry(raw) or _wants_file(raw)):
        return True
    if not context or context.get("topic") != "alarm":
        return False
    if any(word in raw for word in ("在线", "巡检", "订单", "产线", "健康", "知识")) and not any(word in raw for word in _ALARM):
        return False
    return _continues(raw)


def history_text(content: str) -> str:
    return _FENCE.sub("", content or "").strip()


def blocks_in(content: str | None) -> list | None:
    match = re.search(r"```omes-blocks\s*\n([\s\S]*?)```", content or "")
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    blocks = payload.get("blocks") if isinstance(payload, dict) else None
    return blocks if isinstance(blocks, list) else None


def run(portal, sessions: SessionStore, session_id: str, operator: str, question: str) -> Outcome:
    if portal is None:
        raise BusinessError("告警查询不可用")
    previous = sessions.analysis_of(session_id) or {}
    plan = _plan(question, previous)
    rows, response = _alarms(portal, plan["days"], plan["sn"])
    grouped = _grouped(rows, plan["group"])
    devices = {str(row.get("sn") or "").strip() for row in rows if str(row.get("sn") or "").strip()}
    total = _page_total(response)
    if total is None:
        scope = f"近 {plan['days']} 天内当前页共 {len(rows)} 条，最多 {PAGE} 条"
    else:
        scope = f"近 {plan['days']} 天内{_page_phrase(len(rows), response)}，最多 {PAGE} 条"
    if plan["sn"]:
        scope += f"，设备 {plan['sn']}"
    conclusion = scope + f"，涉及 {len(devices)} 台设备。"
    conclusion += "按告警等级统计。" if plan["group"] == "level" else "按设备编号统计。"
    if plan["site_gap"]:
        conclusion += "告警分页没有站点字段，不能按站点过滤或汇总。"
    if not rows:
        conclusion += "这个范围内没有查到告警。"
    dataset_id = uuid.uuid4().hex
    _write_dataset(sessions, dataset_id, session_id, operator, rows)
    if "异常" in question and len(grouped) >= 4:
        odd = detect_anomaly([count for _name, count in grouped])
        names = [grouped[index][0] for index in odd if index < len(grouped)]
        if names:
            conclusion += "数量偏离的是：" + "、".join(names) + "。"
    option = None
    if plan["chart"] and grouped:
        drawn = grouped[:24]
        names = [name for name, _count in drawn]
        values = [count for _name, count in drawn]
        option = generate_echarts(f"近{plan['days']}天告警次数", names, values, plan["kind"])
        if len(grouped) > len(drawn):
            conclusion += "只画了次数最多的 24 个。"
    file_blocks = []
    if rows and plan["formats"]:
        file_blocks = _write_files(
            sessions, session_id, operator, conclusion, rows, grouped, plan["group"], plan["kind"], plan["formats"],
        )
    label = "等级" if plan["group"] == "level" else "设备"
    progress = [f"已识别近 {plan['days']} 天", f"已查询告警 {len(rows)} 条"]
    if file_blocks:
        progress.append("已生成 " + "、".join(block["format"] for block in file_blocks))
    blocks: list[dict] = [
        {"type": "progress", "items": progress},
        {"type": "markdown", "content": conclusion},
        {"type": "metric", "items": _metrics(len(rows), len(devices), total)},
    ]
    if grouped:
        blocks.append({
            "type": "table",
            "columns": [label, "次数"],
            "rows": [[name, count] for name, count in grouped],
        })
    if option:
        blocks.append({"type": "chart", "option": option})
    blocks.extend(file_blocks)
    sessions.save_analysis(session_id, plan, dataset_id, scope)
    parts = [conclusion]
    if option:
        parts.append("```echarts\n" + json.dumps(option, ensure_ascii=False) + "\n```")
    parts.append("```omes-blocks\n" + json.dumps({"blocks": blocks}, ensure_ascii=False) + "\n```")
    thought = f"已识别近 {plan['days']} 天告警，按{label}统计。"
    if plan["formats"]:
        thought += "需要 " + "、".join(plan["formats"]) + "。"
    return Outcome("analysis", thought, "\n\n".join(parts), blocks)


def open_download(sessions: SessionStore, file_id: str, operator: str) -> tuple[Path, str]:
    row = sessions.file_for(file_id, operator)
    if row is None:
        raise BusinessError("文件不存在")
    root = (sessions.path.parent / "files").resolve()
    path = Path(row["path"]).resolve()
    if root != path and root not in path.parents:
        raise BusinessError("文件不存在")
    if not path.is_file():
        raise BusinessError("文件不存在")
    return path, str(row["name"] or path.name)


def _plan(text: str, previous: dict) -> dict:
    fresh = any(word in text for word in _ALARM) and (_entry(text) or _wants_file(text))
    days = _days(text)
    if days is None:
        days = 7 if fresh or not previous.get("days") else int(previous["days"])
    sn = _named_sn(text)
    if not sn and not fresh:
        sn = str(previous.get("sn") or "")
    formats = _formats(text, previous, fresh)
    return {
        "topic": "alarm",
        "days": days,
        "sn": sn,
        "group": _group(text, previous, fresh),
        "kind": _kind(text, previous, fresh),
        "chart": _chart(text, previous, fresh),
        "formats": formats,
        "site_gap": "站点" in text,
    }


def _alarms(portal, days: int, sn: str) -> tuple[list[dict], dict]:
    response = portal.post("/equipRecordAlarm/selectByPage", _alarm_query(sn, PAGE, days))
    data = data_of(response)
    rows = data if isinstance(data, list) else []
    if isinstance(data, dict):
        for key in ("records", "list", "rows"):
            if isinstance(data.get(key), list):
                rows = data[key]
                break
    kept = [row for row in rows if isinstance(row, dict)][:PAGE]
    return kept, response if isinstance(response, dict) else {}


def _metrics(count: int, devices: int, total: int | None) -> list[dict]:
    items = [
        {"label": "告警条数", "value": count},
        {"label": "涉及设备", "value": devices},
    ]
    if total is not None:
        items.append({"label": "合计", "value": total})
    return items


def _grouped(rows: list[dict], by: str) -> list[tuple[str, int]]:
    mapped = []
    for row in rows:
        if by == "level":
            name = _level_name(row.get("level"))
        else:
            name = _device_name(row.get("sn")) if "sn" in row else "-"
        mapped.append({"name": name})
    return [(item["name"], item["count"]) for item in analyze_data(mapped, "name", PAGE)["groups"]]


def _write_dataset(sessions: SessionStore, dataset_id: str, session_id: str, operator: str, rows: list[dict]) -> None:
    folder = sessions.path.parent / "datasets"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{dataset_id}.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, default=str), encoding="utf-8")
    sessions.save_dataset(dataset_id, session_id, operator, str(path), len(rows))


def _write_files(sessions, session_id, operator, conclusion, rows, grouped, by, kind, formats) -> list[dict]:
    folder = sessions.path.parent / "files"
    folder.mkdir(parents=True, exist_ok=True)
    label = "等级" if by == "level" else "设备"
    summary_rows = [[name, count] for name, count in grouped]
    detail_rows = [[
        _device_name(row.get("sn")),
        _level_name(row.get("level")),
        str(row.get("reason") or "")[:200],
        str(row.get("startTime") or ""),
        row.get("state"),
    ] for row in rows]
    calls = []
    planned = []
    for fmt in formats:
        file_id = uuid.uuid4().hex
        path = folder / f"{file_id}.{fmt}"
        call = _file_call(fmt, file_id, path, label, conclusion, summary_rows, detail_rows, grouped, kind)
        if call is None:
            continue
        calls.append(call)
        planned.append((file_id, path, f"设备告警分析.{fmt}", fmt))
    if not calls:
        return []
    for message in invoke_tools(calls):
        if getattr(message, "status", "") == "error":
            raise BusinessError(str(getattr(message, "content", "") or "文件生成失败"))
    blocks = []
    for file_id, path, name, fmt in planned:
        if not path.is_file():
            raise BusinessError("文件生成失败")
        size = path.stat().st_size
        sessions.save_file(file_id, session_id, operator, name, fmt, size, str(path))
        blocks.append({
            "type": "file",
            "fileId": file_id,
            "name": name,
            "format": fmt,
            "size": size,
            "downloadUrl": f"/inspection/ai/files/{file_id}/download",
        })
    return blocks


def _file_call(fmt, file_id, path, label, conclusion, summary_rows, detail_rows, grouped, kind):
    if fmt == "xlsx":
        args = {
            "path": str(path),
            "summary_columns_json": json.dumps([label, "次数"], ensure_ascii=False),
            "summary_rows_json": json.dumps(summary_rows, ensure_ascii=False),
            "detail_columns_json": json.dumps(["设备", "等级", "原因", "开始时间", "状态"], ensure_ascii=False),
            "detail_rows_json": json.dumps(detail_rows, ensure_ascii=False, default=str),
        }
        name = "generate_excel"
    elif fmt in _FILE_TOOLS:
        args = {
            "path": str(path),
            "title": "设备告警分析",
            "summary": conclusion,
            "columns_json": json.dumps([label, "次数"], ensure_ascii=False),
            "rows_json": json.dumps(summary_rows, ensure_ascii=False),
        }
        name = _FILE_TOOLS[fmt]
    elif fmt == "png" and grouped:
        shown = grouped[:24]
        args = {
            "path": str(path),
            "title": "设备告警分析",
            "labels_json": json.dumps([item[0] for item in shown], ensure_ascii=False),
            "values_json": json.dumps([item[1] for item in shown]),
            "kind": kind or "bar",
        }
        name = "generate_matplotlib"
    else:
        return None
    return {"name": name, "args": args, "id": file_id, "type": "tool_call"}


def _entry(text: str) -> bool:
    return any(word in text for word in _ENTRY)


def _continues(text: str) -> bool:
    if _DAY.search(text) or "改成" in text or "改为" in text:
        return True
    if any(word in text for word in ("图", "柱", "折线", "饼")):
        return True
    if "只看" in text or _named_sn(text):
        return True
    return "导出" in text or "再出" in text or "再生成" in text or _wants_file(text)


def _wants_picture(text: str) -> bool:
    return any(word in text for word in ("图", "柱", "折线", "饼", "趋势", "排名", "对比"))


def _wants_excel(text: str) -> bool:
    return _EXCEL.search(text) is not None


def _wants_file(text: str) -> bool:
    return _wants_excel(text) or _PDF.search(text) is not None or _WORD.search(text) is not None or _PPT.search(text) is not None or _PNG.search(text) is not None


def _formats(text: str, previous: dict, fresh: bool) -> list[str]:
    found = []
    if _wants_excel(text):
        found.append("xlsx")
    if _PDF.search(text):
        found.append("pdf")
    if _WORD.search(text):
        found.append("docx")
    if _PPT.search(text):
        found.append("pptx")
    if _PNG.search(text):
        found.append("png")
    if found:
        return found
    if fresh:
        return []
    stored = previous.get("formats")
    if isinstance(stored, list) and stored:
        return [item for item in stored if item in ("xlsx", "pdf", "docx", "pptx", "png")]
    return []


def _days(text: str) -> int | None:
    match = _DAY.search(text)
    if not match:
        return None
    number = next(int(group) for group in match.groups() if group)
    return max(1, min(30, number))


def _named_sn(text: str) -> str:
    if "站点" in text:
        return ""
    match = _SN.search(text)
    if not match or not looks_like_equip_code(match.group(1)):
        return ""
    return match.group(1)


def _group(text: str, previous: dict, fresh: bool) -> str:
    if "等级" in text:
        return "level"
    if "设备" in text or "站点" in text or fresh:
        return "sn"
    return previous.get("group") or "sn"


def _kind(text: str, previous: dict, fresh: bool) -> str:
    if "折线" in text:
        return "line"
    if "饼" in text:
        return "pie"
    if "柱" in text or fresh:
        return "bar"
    return previous.get("kind") or "bar"


def _chart(text: str, previous: dict, fresh: bool) -> bool:
    if _wants_picture(text):
        return True
    if fresh:
        return False
    return bool(previous.get("chart"))


def _level_name(value) -> str:
    if value is None or value == "":
        return "-"
    return _LEVELS.get(str(value).strip(), str(value).strip())


def _device_name(value) -> str:
    text = "" if value is None else str(value).strip()
    return text or "-"
