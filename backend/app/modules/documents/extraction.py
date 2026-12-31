"""Turn a PDF or DOCX into clean lines of text that remember where they came from."""

import re
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from typing import BinaryIO

import docx
import pypdfium2 as pdfium
from docx.document import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.styles.style import BaseStyle
from lxml import etree

from app.modules.documents.file_check import PDF

MAX_PAGES = 500
MAX_CHARACTERS = 2_000_000
MAX_XML_BYTES = 20 * 1024 * 1024  # parsing XML takes about 25 times its size in memory
MIN_LETTERS_PER_PAGE = 25  # scanner apps stamp their name on every page of a scan
PAGE_EDGE_LINES = 5


class ExtractionError(Exception):
    """The file itself is the problem, so trying again will not help. The user sees the code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Line:
    text: str
    page: int | None = None  # PDF only, counted from 1: a DOCX has no fixed pages
    level: int | None = None  # only for a heading; 1 is the highest


@dataclass(frozen=True)
class ExtractedText:
    lines: list[Line]
    page_count: int | None


def extract_text(file: BinaryIO, mime_type: str) -> ExtractedText:
    """Not thread-safe: PDFium allows one call at a time in the whole process."""
    extracted = _extract_pdf(file) if mime_type == PDF else _extract_docx(file)
    letters = sum(char.isalnum() for line in extracted.lines for char in line.text)
    if letters < MIN_LETTERS_PER_PAGE * (extracted.page_count or 0) or not letters:
        raise ExtractionError("no_text_layer")
    return extracted


def clean_lines(text: str) -> list[str]:
    """Split into lines without extra spaces, invisible characters or empty lines."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return [clean for line in lines if (clean := _clean(line))]


def _clean(line: str) -> str:
    # Category C is control, invisible and private-use characters, such as Word's own bullets.
    visible = "".join(char for char in line if unicodedata.category(char)[0] != "C")
    # "ộ" can be one character or three. NFC picks one, so that equal words compare as equal.
    return unicodedata.normalize("NFC", visible).strip()


# --- Headings

_HEADING = re.compile(
    r"(phần|phụ lục|chương|mục|điều)\s+(\d+[a-zđ]?|[ivxlc]+)\s*([.:–-](?!\d)|$)", re.IGNORECASE
)
_HEADING_LEVELS = {"phần": 1, "phụ lục": 1, "chương": 2, "mục": 3, "điều": 4}
_DOT_LEADERS = re.compile(r"\.{4}|…{2}|(\. ){4}")


def heading_level(text: str) -> int | None:
    """Recognise the headings of Vietnamese regulations, such as "Điều 5. Nghỉ phép năm"."""
    match = _HEADING.match(text)
    if match is None or _DOT_LEADERS.search(text):  # dots: a line in the table of contents
        return None
    return _HEADING_LEVELS[match[1].lower()]


# --- PDF


def _extract_pdf(file: BinaryIO) -> ExtractedText:
    try:
        with closing(pdfium.PdfDocument(file)) as pdf:
            page_count = len(pdf)
            if page_count > MAX_PAGES:
                raise ExtractionError("document_too_long")
            pages = _read_pages(pdf)
    except pdfium.PdfiumError as error:
        needs_password = error.err_code == pdfium.raw.FPDF_ERR_PASSWORD
        code = "password_protected" if needs_password else "unreadable_file"
        raise ExtractionError(code) from error

    lines = [
        Line(text, page=page_no, level=heading_level(text))
        for page_no, texts in enumerate(_without_repeated_lines(pages), start=1)
        for text in texts
    ]
    return ExtractedText(lines, page_count)


def _read_pages(pdf: pdfium.PdfDocument) -> list[list[str]]:
    pages = []
    total = 0
    for index in range(len(pdf)):
        with closing(pdf[index]) as page, closing(page.get_textpage()) as text_page:
            total += text_page.count_chars()
            if total > MAX_CHARACTERS:
                raise ExtractionError("document_too_long")
            pages.append(clean_lines(text_page.get_text_bounded()))
    return pages


def _without_repeated_lines(pages: list[list[str]]) -> list[list[str]]:
    """Drop headers and footers, which would otherwise cut sentences that continue overleaf.

    Both ends of a page are checked for both, because Word writes the footer before the text.
    The first copy of each line stays, so nothing disappears from the document completely.
    """
    counts = Counter(
        key
        for page_no, lines in enumerate(pages, start=1)
        for key in {key for i in _edges(lines) for key in _repeat_keys(lines[i], page_no)}
    )
    repeated = {key for key, count in counts.items() if count >= 3 and count > len(pages) / 2}
    seen: set[str] = set()
    result = []
    for page_no, lines in enumerate(pages, start=1):
        dropped = set()
        for i in _edges(lines):
            keys = _repeat_keys(lines[i], page_no) & repeated
            if keys & seen:
                dropped.add(i)
            seen |= keys
        result.append([line for i, line in enumerate(lines) if i not in dropped])
    return result


def _edges(lines: list[str]) -> list[int]:
    return [
        i for i in range(len(lines)) if i < PAGE_EDGE_LINES or i >= len(lines) - PAGE_EDGE_LINES
    ]


def _repeat_keys(line: str, page_no: int) -> set[str]:
    """The line itself, and the line with one number replaced by its distance to the page number.

    "Trang 4/20" and "Trang 5/20" share a key, while "Thực lĩnh: 9.000" and "Thực lĩnh: 7.500"
    do not, so the amounts in a file of payslips are safe.
    """
    return {line} | {
        f"{line[: number.start()]}<{int(number[0]) - page_no}>{line[number.end() :]}"
        for number in re.finditer(r"\d{1,4}", line)
    }


# --- DOCX

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_PARAGRAPH, _TABLE, _ROW, _CELL = qn("w:p"), qn("w:tbl"), qn("w:tr"), qn("w:tc")
# Form fields, tracked insertions and similar wrap ordinary content.
_WRAPPERS = {qn(f"w:{name}") for name in ("sdt", "sdtContent", "customXml", "ins", "moveTo")}
# python-docx's own paragraph.text silently skips the text inside such wrappers.
_text_nodes = etree.XPath(
    ".//*[self::w:t or self::w:p or self::w:br or self::w:cr or self::w:noBreakHyphen"
    " or self::w:tab[parent::w:r]][not(ancestor::w:moveFrom or ancestor::mc:Fallback)]",
    namespaces={"w": _W, "mc": _MC},
)
_BREAKS = {_PARAGRAPH: "\n", qn("w:br"): "\n", qn("w:cr"): "\n", qn("w:tab"): "\t"}


def _extract_docx(file: BinaryIO) -> ExtractedText:
    try:
        with zipfile.ZipFile(file) as archive:
            xml_bytes = sum(
                entry.file_size
                for entry in archive.infolist()
                if entry.filename.lower().endswith((".xml", ".rels"))
            )
        if xml_bytes > MAX_XML_BYTES:
            raise ExtractionError("document_too_long")
        document = docx.Document(file)
    except ExtractionError:
        raise
    except Exception as error:  # python-docx has no common error for a damaged file
        raise ExtractionError("unreadable_file") from error

    levels = _style_levels(document)
    lines = []
    total = 0
    for style_id, text in _blocks(document.element.body):
        if style_id in levels and levels[style_id] is None:
            continue
        for clean in clean_lines(text):
            total += len(clean)
            if total > MAX_CHARACTERS:
                raise ExtractionError("document_too_long")
            lines.append(Line(clean, level=levels.get(style_id) or heading_level(clean)))
    return ExtractedText(lines, page_count=None)


def _style_levels(document: Document) -> dict[str | None, int | None]:
    """Heading level by style ID. None marks the table of contents, which only repeats headings."""
    levels: dict[str | None, int | None] = {}
    for style in document.styles:
        if style.type != WD_STYLE_TYPE.PARAGRAPH:
            continue
        for name in _style_names(style):
            if match := re.fullmatch(r"heading (\d)", name):
                levels[style.style_id] = int(match[1])
                break
            if re.fullmatch(r"toc (\d|heading)", name):
                levels[style.style_id] = None
                break
    return levels


def _style_names(style: BaseStyle | None) -> Iterator[str]:
    """The style's own name, then the names of the styles it is based on."""
    for _ in range(10):  # a damaged file can contain two styles that are based on each other
        if style is None:
            return
        yield (style.name or "").lower()
        style = style.base_style


def _blocks(container: etree._Element) -> Iterator[tuple[str | None, str]]:
    """Paragraphs as (style ID, text) and table rows as (None, "cell | cell"), in order."""
    for child in _children(container):
        if child.tag == _PARAGRAPH:
            yield child.style, _paragraph_text(child)
        elif child.tag == _TABLE:
            for row in _children(child):
                if row.tag == _ROW:
                    cells = [_cell_text(cell) for cell in _children(row) if cell.tag == _CELL]
                    yield None, " | ".join(cells) if any(cells) else ""


def _children(element: etree._Element) -> Iterator[etree._Element]:
    for child in element:
        if child.tag in _WRAPPERS:
            yield from _children(child)
        else:
            yield child


def _cell_text(cell: etree._Element) -> str:
    return " ".join(line for _, text in _blocks(cell) for line in clean_lines(text))


def _paragraph_text(paragraph: etree._Element) -> str:
    parts = []
    for node in _text_nodes(paragraph):
        if node.tag == qn("w:noBreakHyphen"):
            parts.append("-")
        else:
            parts.append(_BREAKS.get(node.tag) or node.text or "")
    return "".join(parts)
