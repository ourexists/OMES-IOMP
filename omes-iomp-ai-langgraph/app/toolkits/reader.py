"""Path entry for xlsx, pdf and docx. Parsing stays in the knowledge readers."""

from pathlib import Path

from app.errors import BusinessError

_MAX_BYTES = 8 * 1024 * 1024


def read_excel(path: str) -> str:
    from app.knowledge.store import _read_xlsx

    return _read_xlsx(_bytes(path))


def read_pdf(path: str) -> str:
    from app.knowledge.store import _read_pdf

    return _read_pdf(_bytes(path))


def read_word(path: str) -> str:
    from app.knowledge.store import _read_docx

    return _read_docx(_bytes(path))


def read_text(path: str) -> str:
    from app.knowledge.store import _decode_text

    text = _decode_text(_bytes(path)).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise BusinessError("文件里没有可入库的文字")
    return text


def _bytes(path: str) -> bytes:
    file = Path(path)
    if not file.is_file():
        raise BusinessError("文件无法读取")
    if file.stat().st_size > _MAX_BYTES:
        raise BusinessError("文件不能超过 8MB")
    return file.read_bytes()
