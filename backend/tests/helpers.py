import io
import zipfile

import docx
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.identity.models import User

JWT_SECRET = "test-secret-that-is-at-least-32-characters"
PASSWORD = "only-used-in-tests"
LAN, NAM = "lan@minh-an.example", "nam@minh-an.example"
ADMIN, VY = "admin@minh-an.example", "vy@hai-phong.example"


def make_pdf(pages: list[str], encrypted: bool = False) -> bytes:
    """A small but complete PDF. Every character is stored as its own Unicode number."""
    unicode_map = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"1 beginbfrange <0000> <FFFF> <0000> endbfrange\n"
        b"endcmap end end"
    )
    kids = " ".join(f"{6 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {len(pages)} /Kids [{kids}] >>".encode(),
        b"<< /Type /Font /Subtype /Type0 /BaseFont /Arial /Encoding /Identity-H"
        b" /DescendantFonts [4 0 R] /ToUnicode 5 0 R >>",
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Arial /DW 500"
        b" /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
        _pdf_stream(unicode_map),
    ]
    for i, text in enumerate(pages):
        rows = "".join(
            f"1 0 0 1 40 {800 - 14 * row} Tm <{line.encode('utf-16-be').hex()}> Tj\n"
            for row, line in enumerate(text.splitlines())
        )
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 2000 842] /Contents {7 + 2 * i} 0 R"
            " /Resources << /Font << /F1 3 0 R >> >> >>".encode(),
            _pdf_stream(f"BT /F1 10 Tf\n{rows}ET".encode()),
        ]
    body = b"%PDF-1.7\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n%s\nendobj\n" % (number, content)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    trailer = b"/Size %d /Root 1 0 R" % (len(objects) + 1)
    if encrypted:  # with a password that nobody knows
        key = b"00" * 32
        trailer += (
            b" /ID [<00> <00>] /Encrypt << /Filter /Standard /V 1 /R 2 /P -4 /O <%s> /U <%s> >>"
            % (key, key)
        )
    return b"%sxref\n0 %d\n0000000000 65535 f \n%strailer << %s >>\nstartxref\n%d\n%%%%EOF" % (
        body,
        len(objects) + 1,
        table,
        trailer,
        len(body),
    )


def _pdf_stream(content: bytes) -> bytes:
    return b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)


def make_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def make_docx(*paragraphs: str) -> bytes:
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


LEAVE = "Điều 5. Nghỉ phép năm\nMỗi năm người lao động được nghỉ 12 ngày phép hưởng nguyên lương."
PDF = make_pdf([LEAVE])
DOCX = make_docx(*LEAVE.splitlines())
SCAN = make_pdf(["", ""])  # pages without any text, like a scanned paper


def login(client: TestClient, email: str, password: str = PASSWORD) -> Response:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def auth(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email).json()['access_token']}"}


def get_user(session: Session, email: str) -> User:
    return session.scalars(select(User).where(User.email == email)).one()


def everything_logged(caplog: pytest.LogCaptureFixture) -> str:
    """caplog.text has only the messages. Our log lines also carry extra fields."""
    return caplog.text + str([vars(record) for record in caplog.records])
