"""One table of numbers, four files. Generators do not query the database."""

from pathlib import Path

_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\msyh.ttf"),
    Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
)
_pdf_font = None


def cjk_font() -> Path | None:
    for path in _FONT_CANDIDATES:
        if path.is_file():
            return path
    return None


def generate_excel(path: Path, summary_columns: list[str], summary_rows: list[list], detail_columns: list[str], detail_rows: list[list]) -> Path:
    from openpyxl import Workbook

    book = Workbook()
    summary = book.active
    summary.title = "汇总"
    summary.append(summary_columns)
    for row in summary_rows:
        summary.append(list(row))
    detail = book.create_sheet("明细")
    detail.append(detail_columns)
    for row in detail_rows:
        detail.append(list(row))
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path


def generate_pdf(path: Path, title: str, summary: str, columns: list[str], rows: list[list]) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    font = _font_name()
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    y = _line(sheet, font, 14, 48, y, title)
    for line in (summary or "").splitlines():
        y = _line(sheet, font, 10, 48, y, line)
    y = _line(sheet, font, 10, 48, y, "  ".join(columns))
    for row in rows:
        y = _line(sheet, font, 10, 48, y, "  ".join(str(cell) for cell in row))
    sheet.save()
    return path


def generate_word(path: Path, title: str, summary: str, columns: list[str], rows: list[list]) -> Path:
    from docx import Document

    document = Document()
    document.add_heading(title or "报告", level=1)
    if summary:
        document.add_paragraph(summary)
    table = document.add_table(rows=1, cols=max(1, len(columns)))
    for index, name in enumerate(columns):
        table.rows[0].cells[index].text = str(name)
    for row in rows:
        cells = table.add_row().cells
        for index, value in enumerate(row):
            if index < len(cells):
                cells[index].text = str(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path


def generate_ppt(path: Path, title: str, summary: str, columns: list[str], rows: list[list]) -> Path:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    layout = presentation.slide_layouts[6] if len(presentation.slide_layouts) > 6 else presentation.slide_layouts[0]
    slide = presentation.slides.add_slide(layout)
    box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.8))
    box.text_frame.text = title or "报告"
    if summary:
        note = slide.shapes.add_textbox(Inches(0.5), Inches(1.1), Inches(9), Inches(0.6))
        note.text_frame.text = summary
    width = max(1, len(columns))
    table_shape = slide.shapes.add_table(len(rows) + 1, width, Inches(0.5), Inches(1.9), Inches(9), Inches(0.35 * (len(rows) + 1)))
    table = table_shape.table
    for index, name in enumerate(columns):
        table.cell(0, index).text = str(name)
    for row_index, row in enumerate(rows, start=1):
        for index, value in enumerate(row[:width]):
            table.cell(row_index, index).text = str(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(path)
    return path


def _font_name() -> str:
    global _pdf_font
    if _pdf_font:
        return _pdf_font
    path = cjk_font()
    if path is None:
        _pdf_font = "Helvetica"
        return _pdf_font
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if path.suffix.lower() == ".ttc":
        pdfmetrics.registerFont(TTFont("AppCJK", str(path), subfontIndex=0))
    else:
        pdfmetrics.registerFont(TTFont("AppCJK", str(path)))
    _pdf_font = "AppCJK"
    return _pdf_font


def _line(sheet, font: str, size: int, x: int, y: int, text: str) -> int:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase.pdfmetrics import stringWidth

    limit = A4[0] - x - 48
    for piece in _wrap(_printable(text, font), font, size, limit, stringWidth):
        if y < 48:
            sheet.showPage()
            y = 800
        sheet.setFont(font, size)
        sheet.drawString(x, y, piece)
        y -= size + 6
    return y


def _wrap(text: str, font: str, size: int, limit: float, measure) -> list[str]:
    if not text or measure(text, font, size) <= limit:
        return [text or ""]
    lines = []
    current = ""
    for char in text:
        trial = current + char
        if current and measure(trial, font, size) > limit:
            lines.append(current)
            current = char
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _printable(text: str, font: str) -> str:
    if font != "Helvetica":
        return text or ""
    return (text or "").encode("latin-1", "replace").decode("latin-1")
