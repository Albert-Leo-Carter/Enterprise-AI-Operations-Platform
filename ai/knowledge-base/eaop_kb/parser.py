"""Multi-format enterprise document parser (MD, TXT, JSON, CSV, HTML, PDF, DOCX, XLSX)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser


@dataclass(frozen=True)
class ParsedSection:
    section_title: str
    page_anchor: str
    text: str


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip = False
        elif tag.lower() in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self._parts.append(data.strip() + " ")

    def get_text(self) -> str:
        return re.sub(r"\n{3,}", "\n\n", "".join(self._parts)).strip()


def compute_sha256(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes).hexdigest()


def _parse_markdown(text: str) -> list[ParsedSection]:
    lines = text.splitlines()
    sections: list[ParsedSection] = []
    current_title = "Overview"
    buf: list[str] = []
    section_idx = 1

    for line in lines:
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            body = "\n".join(buf).strip()
            if body:
                sections.append(ParsedSection(current_title, f"section:{section_idx}", body))
                section_idx += 1
            current_title = heading.group(2).strip()[:120]
            buf = []
        else:
            buf.append(line)

    tail = "\n".join(buf).strip()
    if tail:
        sections.append(ParsedSection(current_title, f"section:{section_idx}", tail))
    return sections or [ParsedSection("Overview", "section:1", text.strip())]


def _parse_csv(text: str) -> list[ParsedSection]:
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return []
    header = rows[0]
    lines = [" | ".join(header)]
    for row in rows[1:]:
        lines.append(" | ".join(row))
    return [ParsedSection("CSV Table", "sheet:1", "\n".join(lines))]


def _parse_json(text: str) -> list[ParsedSection]:
    obj = json.loads(text)
    pretty = json.dumps(obj, ensure_ascii=False, indent=2)
    return [ParsedSection("JSON Document", "root", pretty)]


def _parse_html(text: str) -> list[ParsedSection]:
    extractor = _HTMLTextExtractor()
    extractor.feed(text)
    cleaned = extractor.get_text()
    return [ParsedSection("HTML Content", "page:1", cleaned)] if cleaned else []


def _parse_pdf(raw_bytes: bytes) -> list[ParsedSection]:
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        # Safe text fallback if pypdf is not installed in minimal environments
        decoded = raw_bytes.decode("utf-8", errors="ignore").strip()
        return [ParsedSection("PDF Document", "page:1", decoded)] if decoded else []

    reader = PdfReader(io.BytesIO(raw_bytes))
    sections: list[ParsedSection] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            sections.append(ParsedSection(f"Page {idx}", f"page:{idx}", txt))
    return sections


def _parse_docx(raw_bytes: bytes) -> list[ParsedSection]:
    try:
        import docx  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        decoded = raw_bytes.decode("utf-8", errors="ignore").strip()
        return [ParsedSection("DOCX Document", "page:1", decoded)] if decoded else []

    doc = docx.Document(io.BytesIO(raw_bytes))
    sections: list[ParsedSection] = []
    current_title = "Document"
    buf: list[str] = []
    sec_idx = 1
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style_name = (p.style.name or "").lower() if p.style else ""
        if style_name.startswith("heading"):
            if buf:
                sections.append(ParsedSection(current_title, f"section:{sec_idx}", "\n".join(buf)))
                sec_idx += 1
                buf = []
            current_title = text[:120]
        else:
            buf.append(text)
    if buf:
        sections.append(ParsedSection(current_title, f"section:{sec_idx}", "\n".join(buf)))
    return sections


def _parse_xlsx(raw_bytes: bytes) -> list[ParsedSection]:
    try:
        import openpyxl  # type: ignore[import-not-found]
    except ModuleNotFoundError:
        decoded = raw_bytes.decode("utf-8", errors="ignore").strip()
        return [ParsedSection("XLSX Workbook", "sheet:1", decoded)] if decoded else []

    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    sections: list[ParsedSection] = []
    for name in wb.sheetnames:
        ws = wb[name]
        rows = []
        for row in ws.iter_rows(values_only=True):
            vals = [str(c) if c is not None else "" for c in row]
            if any(vals):
                rows.append(" | ".join(vals))
        if rows:
            sections.append(ParsedSection(name[:120], f"sheet:{name}", "\n".join(rows)))
    wb.close()
    return sections


def parse_document(filename: str, raw_bytes: bytes, file_type: str | None = None) -> list[ParsedSection]:
    """Parse raw document bytes into structured sections with title and page/sheet anchors."""
    ext = (file_type or "").strip().lower().lstrip(".")
    if not ext and "." in filename:
        ext = filename.rsplit(".", 1)[-1].strip().lower()
    ext = ext or "txt"

    if ext == "pdf":
        return _parse_pdf(raw_bytes)
    if ext == "docx":
        return _parse_docx(raw_bytes)
    if ext == "xlsx":
        return _parse_xlsx(raw_bytes)

    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    if ext in {"md", "markdown"}:
        return _parse_markdown(text)
    if ext == "csv":
        return _parse_csv(text)
    if ext == "json":
        return _parse_json(text)
    if ext in {"html", "htm"}:
        return _parse_html(text)
    return [ParsedSection("Text Document", "page:1", text)]
