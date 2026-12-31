import hashlib

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.auditing.models import AuditEvent
from app.modules.documents import service
from app.modules.documents.file_check import MAX_FILE_BYTES
from app.modules.documents.models import Document, DocumentVersion
from tests.helpers import DOCX, LAN, NAM, PDF, VY, auth, get_user, make_zip

pytestmark = pytest.mark.usefixtures("demo_companies")

URL = "/api/v1/documents"


def upload(
    client: TestClient,
    email: str = LAN,
    content: bytes = PDF,
    name: str = "a.pdf",
    **fields: object,
) -> Response:
    data = {"title": "Nội quy lao động", "classification": 1} | fields
    return client.post(
        URL,
        headers=auth(client, email),
        files={"file": (name, content, "application/pdf")},
        data={key: str(value) for key, value in data.items()},
    )


def upload_and_get(client: TestClient, **fields: object) -> dict:
    """The document as it is after the processing that follows the upload."""
    response = upload(client, **fields)
    assert response.status_code == 202, response.text
    return client.get(f"{URL}/{response.json()['id']}", headers=auth(client, LAN)).json()


def assert_nothing_was_kept(client: TestClient, session: Session) -> None:
    assert list(client.app.state.storage._root.iterdir()) == []
    assert session.scalar(select(func.count()).select_from(Document)) == 0
    assert session.scalar(select(func.count()).select_from(DocumentVersion)) == 0


@pytest.mark.parametrize(("content", "name"), [(PDF, "Nội quy 2026.PDF"), (DOCX, "Nội quy.docx")])
def test_upload_then_download(
    client: TestClient, session: Session, content: bytes, name: str
) -> None:
    response = upload(client, content=content, name=name)

    assert response.status_code == 202, response.text
    document = response.json()
    assert (document["title"], document["classification"]) == ("Nội quy lao động", 1)
    assert document["department_id"] is None
    version = document["current_version"]
    assert (version["version_no"], version["status"], version["file_name"]) == (1, "uploaded", name)
    assert "storage_key" not in version
    assert session.scalar(select(DocumentVersion.sha256)) == hashlib.sha256(content).hexdigest()

    file = client.get(f"{URL}/{document['id']}/file", headers=auth(client, NAM))

    assert file.content == content
    assert file.headers["Content-Disposition"].startswith(
        "attachment; filename*=UTF-8''N%E1%BB%99i"
    )
    assert file.headers["X-Content-Type-Options"] == "nosniff"
    events = session.scalars(select(AuditEvent).where(AuditEvent.resource_type == "document"))
    assert [(event.action, event.outcome) for event in events] == [
        ("document.upload", "success"),
        ("document.download", "success"),
    ]


# --- AC-04: refused uploads leave nothing behind

NOT_A_DOCUMENT = b"MZ\x90\x00 this is a Windows program"
BOMB = make_zip(
    {"[Content_Types].xml": b"", "word/document.xml": b"", "word/big.bin": bytes(101 * 1024 * 1024)}
)


@pytest.mark.parametrize(
    ("name", "content"),
    [
        pytest.param("program.pdf", NOT_A_DOCUMENT, id="program renamed to pdf"),
        pytest.param("program.docx", NOT_A_DOCUMENT, id="program renamed to docx"),
        pytest.param("a.docx", PDF, id="pdf named docx"),
        pytest.param("a.pdf", DOCX, id="docx named pdf"),
        pytest.param("a.docx", make_zip({"a.txt": b"hi"}), id="zip that is not a docx"),
        pytest.param("a.docx", BOMB, id="zip bomb"),
        pytest.param("a.docx", DOCX[:-30], id="cut off docx"),
        pytest.param("a.txt", b"hello", id="text"),
        pytest.param("pdf", PDF, id="no extension"),
        pytest.param("a.pdf", b"", id="empty"),
    ],
)
def test_wrong_file_type_gets_415(
    client: TestClient, session: Session, name: str, content: bytes
) -> None:
    response = upload(client, name=name, content=content)

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_file_type"
    assert_nothing_was_kept(client, session)


@pytest.mark.parametrize(
    ("size", "code"),
    [(MAX_FILE_BYTES + 1, "file_too_large"), (MAX_FILE_BYTES + 2**21, "request_too_large")],
)
def test_too_large_file_gets_413(
    client: TestClient, session: Session, size: int, code: str
) -> None:
    response = upload(client, content=PDF.ljust(size, b"x"))

    assert response.status_code == 413
    assert response.json()["error"]["code"] == code
    assert_nothing_was_kept(client, session)


def test_largest_allowed_file_is_accepted(client: TestClient) -> None:
    assert upload(client, content=PDF.ljust(MAX_FILE_BYTES, b"x")).status_code == 202


def test_other_requests_have_a_smaller_limit(client: TestClient) -> None:
    response = client.post("/api/v1/auth/login", json={"email": LAN, "password": "x" * 2**20})

    assert response.status_code == 413


def test_failed_save_removes_the_file(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(service.auditing, "record", broken)

    assert upload(client).status_code == 500
    assert_nothing_was_kept(client, session)


# --- Who may upload what


def test_employee_may_not_upload(client: TestClient, session: Session) -> None:
    response = upload(client, NAM)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"
    assert_nothing_was_kept(client, session)


def test_own_department_and_own_clearance_are_allowed(client: TestClient, session: Session) -> None:
    own = get_user(session, LAN).department_id

    response = upload(client, department_id=own, classification=2)

    assert response.status_code == 202
    assert response.json()["department_id"] == str(own)


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("above clearance", "classification_above_clearance"),
        ("other department", "department_not_allowed"),
        ("other company", "department_not_allowed"),
    ],
)
def test_upload_and_update_cannot_go_beyond_own_rights(
    client: TestClient, session: Session, case: str, code: str
) -> None:
    fields = {
        "above clearance": {"classification": 3},
        "other department": {"department_id": str(get_user(session, NAM).department_id)},
        "other company": {"department_id": str(get_user(session, VY).department_id)},
    }[case]

    refused = upload(client, **fields)
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, code)
    assert_nothing_was_kept(client, session)

    document = upload_and_get(client)
    url = f"{URL}/{document['id']}"
    refused = client.patch(url, headers=auth(client, LAN), json=fields)
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, code)
    assert client.get(url, headers=auth(client, LAN)).json() == document


# --- Input


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        ("../../etc/evil.pdf", "evil.pdf"),
        ("C:\\Users\\lan\\luong.pdf", "luong.pdf"),
        ("a\u202efdp.exe.pdf", "afdp.exe.pdf"),  # an invisible character that reverses text
        ("No\u0323\u0302i quy.pdf", "Nội quy.pdf"),
        ("x" * 300 + ".pdf", "x" * 251 + ".pdf"),
    ],
)
def test_file_name_is_cleaned(client: TestClient, sent: str, kept: str) -> None:
    response = upload(client, name=sent)

    assert response.json()["current_version"]["file_name"] == kept
    (stored,) = client.app.state.storage._root.iterdir()
    assert len(stored.name) == 32  # a random key, nothing from the name above


@pytest.mark.parametrize(
    "fields",
    [{"title": "  "}, {"title": "a\x00b"}, {"title": "x" * 301}]
    + [{"classification": value} for value in (-1, 4, "secret")]
    + [{"department_id": "HR"}],
)
def test_bad_fields_get_422(client: TestClient, session: Session, fields: dict) -> None:
    assert upload(client, **fields).status_code == 422
    assert_nothing_was_kept(client, session)


# --- Update


def test_update_changes_only_what_is_sent(client: TestClient, session: Session) -> None:
    own = str(get_user(session, LAN).department_id)
    before = upload_and_get(client, department_id=own, classification=2)
    url, headers = f"{URL}/{before['id']}", auth(client, LAN)

    after = client.patch(url, headers=headers, json={"title": "Tên mới"}).json()
    waiting = before["current_version"] | {"status": "uploaded"}  # its vectors contain the title
    assert after == before | {"title": "Tên mới", "current_version": waiting}

    # Null is a value here: it shares the document with the whole company.
    after = client.patch(url, headers=headers, json={"department_id": None, "classification": 1})
    assert after.json() == before | {
        "title": "Tên mới",
        "department_id": None,
        "classification": 1,
    }
    assert client.get(url, headers=auth(client, NAM)).status_code == 200

    details = session.scalars(
        select(AuditEvent.detail).where(AuditEvent.action == "document.update")
    ).all()
    assert details == [{"changed": ["title"]}, {"changed": ["classification", "department_id"]}]


@pytest.mark.parametrize(
    "body", [{"title": None}, {"classification": None}, {"title": " "}, {"created_by": "x"}]
)
def test_bad_updates_get_422(client: TestClient, body: dict) -> None:
    url = f"{URL}/{upload(client).json()['id']}"

    assert client.patch(url, headers=auth(client, LAN), json=body).status_code == 422
