import io
import unicodedata

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from app.modules.documents import extraction
from app.modules.documents.extraction import (
    ExtractionError,
    clean_lines,
    extract_text,
    heading_level,
)
from app.modules.documents.file_check import DOCX as DOCX_TYPE
from app.modules.documents.file_check import PDF as PDF_TYPE
from tests.helpers import SCAN, make_docx, make_pdf, make_zip

BODY = "Người lao động làm việc từ 8 giờ đến 17 giờ, nghỉ trưa một giờ."


def read_pdf(*pages: str) -> list[tuple[int | None, str]]:
    extracted = extract_text(io.BytesIO(make_pdf(list(pages))), PDF_TYPE)
    assert extracted.page_count == len(pages)
    return [(line.page, line.text) for line in extracted.lines]


def read_docx(document: docx.document.Document) -> list[tuple[int | None, str]]:
    buffer = io.BytesIO()
    document.save(buffer)
    extracted = extract_text(buffer, DOCX_TYPE)
    assert extracted.page_count is None
    return [(line.level, line.text) for line in extracted.lines]


def error_code(content: bytes, mime_type: str) -> str:
    with pytest.raises(ExtractionError) as error:
        extract_text(io.BytesIO(content), mime_type)
    return error.value.code


# --- Cleaning


def test_both_ways_to_write_vietnamese_become_the_same() -> None:
    decomposed = unicodedata.normalize("NFD", BODY)
    assert decomposed != BODY

    assert clean_lines(decomposed) == [BODY]
    assert read_pdf(decomposed) == [(1, BODY)]


def test_clean_lines_drops_what_cannot_be_seen() -> None:
    text = "\ufeffNghỉ\u00a0 \tphép\u200b  năm\x00 \r\n\r\n \uf0b7 12 ngày\x0b"

    assert clean_lines(text) == ["Nghỉ phép năm", "12 ngày"]


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("Phụ lục 2: Biểu mẫu", 1),
        ("CHƯƠNG IV", 2),
        ("Mục 1 - Lương", 3),
        ("Điều 5. Nghỉ phép năm", 4),
        ("ĐIỀU 12: THƯỞNG", 4),
        ("Điều 9 của nội quy này.", None),  # a sentence that continues on a new line
        ("Phần 2.500 đồng còn lại", None),
        ("Điều chỉnh lương", None),
        ("Theo Điều 5. Nghỉ phép", None),
        ("Điều 5. Nghỉ phép năm ........ 12", None),  # table of contents
    ],
)
def test_heading_level(text: str, level: int | None) -> None:
    assert heading_level(text) == level


# --- PDF


def test_pdf_lines_know_their_page() -> None:
    lines = read_pdf(f"Điều 1. Giờ làm\n{BODY}", "", f"Điều 2. Nghỉ phép\n{BODY}")

    assert lines == [
        (1, "Điều 1. Giờ làm"),
        (1, BODY),
        (3, "Điều 2. Nghỉ phép"),
        (3, BODY),
    ]


@pytest.mark.parametrize("footer_first", [True, False])
def test_headers_and_footers_are_kept_once(footer_first: bool) -> None:
    def page(number: int) -> str:
        middle = "\n".join(f"Đoạn {'ABCD'[number - 1]}{row}. {BODY}" for row in range(12))
        header, footer = "CÔNG TY MINH AN", f"Trang {number}/4"
        parts = [header, footer, middle] if footer_first else [header, middle, footer]
        return "\n".join(parts)

    texts = [text for _, text in read_pdf(*(page(number) for number in range(1, 5)))]

    assert texts.count("CÔNG TY MINH AN") == 1
    assert [text for text in texts if text.endswith("/4")] == ["Trang 1/4"]
    assert len(texts) == 2 + 4 * 12


def test_amounts_on_similar_pages_are_not_mistaken_for_page_numbers() -> None:
    amounts = ["9.000.000", "12.000.000", "8.000.000", "15.000.000"]
    pages = [f"PHIẾU LƯƠNG THÁNG 12\n{BODY}\nThực lĩnh: {amount} đồng" for amount in amounts]

    texts = [text for _, text in read_pdf(*pages)]

    assert [text for text in texts if "Thực lĩnh" in text] == [
        f"Thực lĩnh: {amount} đồng" for amount in amounts
    ]


def test_scans_have_no_text_layer() -> None:
    assert error_code(SCAN, PDF_TYPE) == "no_text_layer"
    # Scanner apps add their name to every page. That is not the text of the document.
    assert error_code(make_pdf(["Scanned by CamScanner"] * 2), PDF_TYPE) == "no_text_layer"
    assert error_code(make_pdf(["Scanned by CamScanner"] * 5), PDF_TYPE) == "no_text_layer"


def test_pdf_that_cannot_be_opened() -> None:
    assert error_code(make_pdf([BODY], encrypted=True), PDF_TYPE) == "password_protected"
    assert error_code(b"%PDF-1.7\nnothing else", PDF_TYPE) == "unreadable_file"


def test_too_long_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(extraction, "MAX_PAGES", 2)
    assert len(read_pdf(BODY, BODY)) == 2
    assert error_code(make_pdf([BODY] * 3), PDF_TYPE) == "document_too_long"

    monkeypatch.setattr(extraction, "MAX_CHARACTERS", 100)
    assert error_code(make_pdf([BODY] * 2), PDF_TYPE) == "document_too_long"
    assert error_code(make_docx(BODY, BODY), DOCX_TYPE) == "document_too_long"

    monkeypatch.setattr(extraction, "MAX_XML_BYTES", 1000)
    assert error_code(make_docx("a"), DOCX_TYPE) == "document_too_long"


# --- DOCX


def test_docx_headings_come_from_styles_or_from_the_text() -> None:
    document = docx.Document()
    document.add_heading("Quy định chung", 1)
    document.add_paragraph("Điều 1. Giờ làm")  # typed by hand, without a heading style
    document.add_paragraph(BODY)
    own_style = document.styles.add_style("Tiêu đề Minh An", 1)
    own_style.base_style = document.styles["Heading 2"]
    document.add_paragraph("Nghỉ phép", style=own_style)

    assert read_docx(document) == [
        (1, "Quy định chung"),
        (4, "Điều 1. Giờ làm"),
        (None, BODY),
        (2, "Nghỉ phép"),
    ]


def test_docx_table_stays_in_its_place() -> None:
    document = docx.Document()
    document.add_paragraph("Trước bảng")
    table = document.add_table(rows=2, cols=2)
    for cell, text in zip(table._cells, ["Cấp bậc", "Phụ cấp", "Giám đốc", ""], strict=True):
        cell.text = text
    table.cell(1, 1).add_table(rows=1, cols=1).cell(0, 0).text = "700.000 đồng"
    document.add_paragraph("Sau bảng")

    assert [text for _, text in read_docx(document)] == [
        "Trước bảng",
        "Cấp bậc | Phụ cấp",
        "Giám đốc | 700.000 đồng",
        "Sau bảng",
    ]


def test_docx_text_inside_wrappers_is_not_lost() -> None:
    document = docx.Document()
    document.styles.add_style("toc 1", 1)

    def add(xml: str) -> None:
        names = nsdecls("w")
        document.element.body.insert(-1, parse_xml(xml.replace(">", f" {names}>", 1)))

    run = "<w:r><w:t xml:space='preserve'>{}</w:t></w:r>"
    contents = (
        "<w:p><w:pPr><w:pStyle w:val='toc1'/></w:pPr>" + run.format("Nghỉ phép 12") + "</w:p>"
    )
    add(
        "<w:sdt><w:sdtContent>"
        f"<w:p>{run.format('Ô nhập trong biểu mẫu')}</w:p></w:sdtContent></w:sdt>"
    )
    add(
        f"<w:p>{run.format('Nghỉ ')}<w:ins w:id='1' w:author='a'>{run.format('14')}</w:ins>"
        "<w:del w:id='2' w:author='a'><w:r><w:delText>12</w:delText></w:r></w:del>"
        f"{run.format(' ngày')}</w:p>"
    )
    add(contents.replace("toc1", document.styles["toc 1"].style_id))

    assert [text for _, text in read_docx(document)] == ["Ô nhập trong biểu mẫu", "Nghỉ 14 ngày"]


def test_docx_that_cannot_be_read() -> None:
    fake = make_zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document/>"})

    assert error_code(fake, DOCX_TYPE) == "unreadable_file"
    assert error_code(make_docx("", " "), DOCX_TYPE) == "no_text_layer"
