"""Pure-stdlib document text extraction supporting Markdown, plain text, and .docx archives."""

from __future__ import annotations

import zipfile
from io import BytesIO
from xml.etree import ElementTree as ET

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _extract_paragraph(p_elem: ET.Element) -> str:
    texts = [node.text for node in p_elem.iter(f"{_W_NS}t") if node.text]
    return "".join(texts).strip()


def _extract_docx_markdown(raw: bytes) -> str:
    try:
        zf = zipfile.ZipFile(BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise ValueError("无效的 .docx 文件格式（无法解析 ZIP 归档）。") from exc
    with zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("无效的 .docx 文件（缺少 word/document.xml）。")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_W_NS}body")
    if body is None:
        return ""

    blocks: list[str] = []
    for child in body:
        if child.tag == f"{_W_NS}p":
            line = _extract_paragraph(child)
            if line:
                blocks.append(line)
        elif child.tag == f"{_W_NS}tbl":
            rows_md: list[str] = []
            for row in child.findall(f"{_W_NS}tr"):
                cells = [
                    " ".join(
                        filter(None, (_extract_paragraph(p) for p in tc.findall(f"{_W_NS}p")))
                    ).replace("|", "\\|")
                    for tc in row.findall(f"{_W_NS}tc")
                ]
                if any(cells):
                    rows_md.append("| " + " | ".join(cells) + " |")
            if rows_md:
                col_count = rows_md[0].count("|") - 1
                sep = "| " + " | ".join(["---"] * max(1, col_count)) + " |"
                blocks.append("\n".join([rows_md[0], sep, *rows_md[1:]]))
    return "\n\n".join(blocks).strip()


def extract_text_from_document_bytes(filename: str, raw: bytes) -> str:
    """Extract normalized plain/Markdown text from .docx, .md, or .txt bytes."""
    if filename.lower().endswith(".docx"):
        return _extract_docx_markdown(raw)
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")
