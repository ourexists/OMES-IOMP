import json

from sqlalchemy import create_engine, text

from app.errors import BusinessError
from app.toolkits import TOOL_NAMES, agent_tools, tool_node
from app.toolkits.analyze import analyze_data, detect_anomaly
from app.toolkits.chart import generate_echarts, generate_matplotlib
from app.toolkits.database import get_schema, query_database, validate_select
from app.toolkits.document import generate_excel, generate_pdf, generate_ppt, generate_word
from app.toolkits.reader import read_excel


def test_attachment_is_read_by_the_toolkit(tmp_path):
    from app.toolkits import read_attachment

    assert read_attachment("手册.txt", "泵压不超过 0.6".encode()) == "泵压不超过 0.6"
    try:
        read_attachment("图.png", b"not-a-text")
        raise AssertionError("png should be rejected")
    except BusinessError as ex:
        assert "只支持" in str(ex)


def test_tool_node_lists_the_five_kits():
    names = [tool.name for tool in agent_tools()]
    assert names == list(TOOL_NAMES)
    assert set(tool_node().tools_by_name) == set(TOOL_NAMES)


def test_sql_stays_a_single_read():
    try:
        validate_select("insert into alarm values (1)")
        raise AssertionError("insert should be rejected")
    except BusinessError as ex:
        assert "只允许" in str(ex)
    try:
        validate_select("select * from t_equip_collect")
        raise AssertionError("collect table should be rejected")
    except BusinessError as ex:
        assert "不能查询" in str(ex)
    try:
        validate_select("select question from knowledge_audit")
        raise AssertionError("audit rows should be rejected")
    except BusinessError as ex:
        assert "不能查询" in str(ex)
    try:
        validate_select("select body from ai.operator_fact")
        raise AssertionError("operator facts should be rejected")
    except BusinessError as ex:
        assert "不能查询" in str(ex)
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("create table alarm (sn text, n int)"))
        conn.execute(text("insert into alarm values ('EQ-1', 2)"))
    rows = query_database("select sn, n from alarm", engine)
    assert rows == [{"sn": "EQ-1", "n": 2}]
    assert get_schema(engine) == [{"table": "alarm", "columns": ["sn", "n"]}]
    checked = validate_select("select sn from alarm", "sqlite").lower()
    assert "limit 500" in checked


def test_analysis_chart_and_documents_share_the_rows(tmp_path):
    rows = [{"name": "EQ-1"}, {"name": "EQ-1"}, {"name": "EQ-2"}]
    summary = analyze_data(rows, "name")
    assert summary["groups"][0] == {"name": "EQ-1", "count": 2}
    wide = [{"name": f"n{index:02d}"} for index in range(30)]
    assert len(analyze_data(wide, "name")["groups"]) == 24
    assert len(analyze_data(wide, "name", 50)["groups"]) == 30
    assert detect_anomaly([1, 2, 3, 4, 100]) == [4]
    labels = [item["name"] for item in summary["groups"]]
    values = [item["count"] for item in summary["groups"]]
    option = generate_echarts("告警", labels, values, "bar")
    assert option["series"][0]["type"] == "bar"
    png = tmp_path / "chart.png"
    generate_matplotlib(png, "告警", labels, values, "bar")
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    grouped = [[item["name"], item["count"]] for item in summary["groups"]]
    excel = tmp_path / "告警.xlsx"
    pdf = tmp_path / "告警.pdf"
    word = tmp_path / "告警.docx"
    ppt = tmp_path / "告警.pptx"
    generate_excel(excel, ["设备", "次数"], grouped, ["设备"], [["EQ-1"]])
    generate_pdf(pdf, "设备告警分析", "共 3 条", ["设备", "次数"], grouped)
    generate_word(word, "设备告警分析", "共 3 条", ["设备", "次数"], grouped)
    generate_ppt(ppt, "设备告警分析", "共 3 条", ["设备", "次数"], grouped)
    assert excel.read_bytes()[:2] == b"PK"
    assert pdf.read_bytes()[:5] == b"%PDF-"
    assert word.read_bytes()[:2] == b"PK"
    assert ppt.read_bytes()[:2] == b"PK"
    text_body = read_excel(str(excel))
    assert "EQ-1" in text_body
    assert json.loads(agent_tools()[4].invoke({
        "title": "告警",
        "labels_json": json.dumps(labels),
        "values_json": json.dumps(values),
        "kind": "bar",
    }))["series"][0]["data"] == values


def test_pdf_keeps_the_tail_of_a_long_conclusion(tmp_path):
    _assert_pdf_keeps_the_tail(tmp_path)


def _assert_pdf_keeps_the_tail(tmp_path):
    from pypdf import PdfReader

    from app.toolkits import document as documents

    tail = "TAIL-9f3c"
    summary = ("近三十天告警结论按页宽折行，后半句不能被截掉。" * 4) + ("alarm conclusion wraps by page width " * 4) + tail
    previous = documents._pdf_font
    try:
        documents._pdf_font = "Helvetica"
        latin = tmp_path / "latin.pdf"
        generate_pdf(latin, "设备告警分析", summary, ["设备", "次数"], [["EQ-1", 2]])
        documents._pdf_font = None
        cjk = tmp_path / "cjk.pdf"
        generate_pdf(cjk, "设备告警分析", summary, ["设备", "次数"], [["EQ-1", 2]])
    finally:
        documents._pdf_font = previous
    for path in (latin, cjk):
        text = "\n".join((page.extract_text() or "") for page in PdfReader(path).pages)
        assert tail in text
        assert all(tail not in line or len(line) < len(summary) for line in text.splitlines())
