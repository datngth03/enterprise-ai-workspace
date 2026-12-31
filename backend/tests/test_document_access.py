"""Every way to reach a document, tried by every kind of user. See TEST_PLAN.md, section 2."""

import io
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.modules.ai_gateway.providers.fake import FakeEmbeddings
from app.modules.auditing.models import AuditEvent
from app.modules.documents.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
)
from app.modules.identity.models import Role, UserRole
from app.modules.organization.models import Department
from tests.helpers import ADMIN, LAN, NAM, PDF, VY, auth, get_user

pytestmark = pytest.mark.usefixtures("demo_companies")

URL = "/api/v1/documents"

# Written by hand from the rule in REQUIREMENTS.md, not computed by the code under test.
# Name: company, department ("all" is the whole company), classification 0 to 3.
EXPECTED = {
    # HR, clearance 2
    LAN: {
        "MinhAn-all-0",
        "MinhAn-all-1",
        "MinhAn-all-2",
        "MinhAn-HR-0",
        "MinhAn-HR-1",
        "MinhAn-HR-2",
    },
    # Sales, clearance 1
    NAM: {"MinhAn-all-0", "MinhAn-all-1", "MinhAn-Sales-0", "MinhAn-Sales-1"},
    # Operations, clearance 1. Being an admin gives no extra documents.
    ADMIN: {"MinhAn-all-0", "MinhAn-all-1", "MinhAn-Ops-0", "MinhAn-Ops-1"},
    # HR of the other company, clearance 2
    VY: {
        "HaiPhong-all-0",
        "HaiPhong-all-1",
        "HaiPhong-all-2",
        "HaiPhong-HR-0",
        "HaiPhong-HR-1",
        "HaiPhong-HR-2",
    },
}
SENTENCE = "Mỗi năm người lao động được nghỉ 12 ngày phép"
DEPARTMENTS = {"HR": "Nhân sự", "Sales": "Kinh doanh", "Ops": "Vận hành"}


@pytest.fixture
def library(client: TestClient, session: Session) -> dict[str, uuid.UUID]:
    """Every department and classification of both companies. Returns name to ID.

    All of them contain the same sentence, so that only the access rule can tell them apart in a
    search. Even the restricted ones have a chunk, as if they became restricted later.
    """
    ids = {}
    (vector,) = FakeEmbeddings().embed([SENTENCE], "document").vectors
    places = [("MinhAn", LAN, ["all", "HR", "Sales", "Ops"]), ("HaiPhong", VY, ["all", "HR"])]
    for company, author_email, departments in places:
        author = get_user(session, author_email)
        for department in departments:
            department_id = session.scalar(
                select(Department.id).where(
                    Department.organization_id == author.organization_id,
                    Department.name == DEPARTMENTS.get(department),
                )
            )
            for level in range(4):
                name = f"{company}-{department}-{level}"
                document = Document(
                    organization_id=author.organization_id,
                    department_id=department_id,
                    title=name,
                    classification=level,
                    created_by=author.id,
                )
                session.add(document)
                session.flush()
                stored = client.app.state.storage.save(io.BytesIO(PDF))
                version = DocumentVersion(
                    organization_id=author.organization_id,
                    document_id=document.id,
                    version_no=1,
                    is_current=True,
                    file_name=f"{name}.pdf",
                    mime_type="application/pdf",
                    size_bytes=stored.size_bytes,
                    sha256=stored.sha256,
                    storage_key=stored.key,
                    status=DocumentStatus.READY,
                )
                session.add(version)
                session.flush()
                session.add(
                    DocumentChunk(
                        organization_id=author.organization_id,
                        document_version_id=version.id,
                        ordinal=1,
                        content=SENTENCE,
                        embedding=vector,
                        embedding_model=FakeEmbeddings.model,
                    )
                )
                ids[name] = document.id
    assert len(ids) == 24
    # Everyone may manage documents here, so that only the document rule decides.
    for email in (NAM, ADMIN):
        user = get_user(session, email)
        user.roles.append(UserRole(role=Role.KNOWLEDGE_MANAGER))
    session.commit()
    return ids


def requests_for(document_id: uuid.UUID) -> dict[str, tuple[str, str, dict | None]]:
    """Every endpoint that takes a document ID. Delete is last, because it ends the document."""
    return {
        "GET /{document_id}": ("GET", f"{URL}/{document_id}", None),
        "GET /{document_id}/file": ("GET", f"{URL}/{document_id}/file", None),
        "PATCH /{document_id}": ("PATCH", f"{URL}/{document_id}", {"title": "changed"}),
        "POST /{document_id}/reprocess": ("POST", f"{URL}/{document_id}/reprocess", None),
        "DELETE /{document_id}": ("DELETE", f"{URL}/{document_id}", None),
    }


def test_no_endpoint_with_an_id_is_missing_here(client: TestClient) -> None:
    with_id = {
        f"{method.upper()} {path.removeprefix(URL)}"
        for path, methods in client.app.openapi()["paths"].items()
        if "{" in path
        for method in methods
    }

    assert with_id == requests_for(uuid.uuid4()).keys()


@pytest.mark.parametrize("email", EXPECTED)
def test_list_shows_exactly_the_readable_documents(
    client: TestClient, library: dict[str, uuid.UUID], email: str
) -> None:
    page = client.get(f"{URL}?limit=100", headers=auth(client, email)).json()

    assert {item["title"] for item in page["items"]} == EXPECTED[email]
    assert page["total"] == len(EXPECTED[email])


@pytest.mark.parametrize("email", EXPECTED)
def test_every_other_way_in_follows_the_same_rule(
    client: TestClient, library: dict[str, uuid.UUID], session: Session, email: str
) -> None:
    session.execute(update(DocumentVersion).values(status="failed"))  # reprocess needs that
    session.commit()
    headers = auth(client, email)
    missing = client.get(f"{URL}/{uuid.uuid4()}", headers=headers).json()["error"]

    for name, document_id in library.items():
        for endpoint, (method, url, body) in requests_for(document_id).items():
            response = client.request(method, url, headers=headers, json=body)
            if name in EXPECTED[email]:
                assert response.status_code in (200, 202, 204), (endpoint, name)
            else:
                assert response.status_code == 404, (endpoint, name)
                error = response.json()["error"]
                # Exactly what a document that does not exist looks like.
                assert (error["code"], error["message"]) == (missing["code"], missing["message"])


def search(client: TestClient, email: str, limit: int = 20) -> list[str]:
    """Titles of the documents found by searching for the sentence that all of them contain."""
    response = client.post(
        "/api/v1/knowledge/search",
        headers=auth(client, email),
        json={"query": SENTENCE, "limit": limit},
    )
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()["items"]]


@pytest.mark.parametrize("email", EXPECTED)
def test_search_finds_exactly_the_readable_documents(
    client: TestClient, library: dict[str, uuid.UUID], email: str
) -> None:
    assert sorted(search(client, email)) == sorted(EXPECTED[email])


@pytest.mark.parametrize("email", EXPECTED)
def test_hidden_documents_do_not_push_results_out(
    client: TestClient, library: dict[str, uuid.UUID], session: Session, email: str
) -> None:
    # Every hidden document now matches better than every readable one.
    (other,) = FakeEmbeddings().embed([SENTENCE + " và một vài từ khác"], "document").vectors
    readable = [library[name] for name in EXPECTED[email]]
    session.execute(
        update(DocumentChunk)
        .where(
            DocumentChunk.document_version_id.in_(
                select(DocumentVersion.id).where(DocumentVersion.document_id.in_(readable))
            )
        )
        .values(embedding=other)
    )
    session.commit()

    assert len(search(client, email, limit=4)) == 4


def test_restricted_documents_are_listed_but_never_searched(
    client: TestClient, library: dict[str, uuid.UUID], session: Session
) -> None:
    get_user(session, LAN).clearance = 3
    session.commit()

    page = client.get(f"{URL}?limit=100", headers=auth(client, LAN)).json()

    listed = {item["title"] for item in page["items"]}
    assert listed == EXPECTED[LAN] | {"MinhAn-all-3", "MinhAn-HR-3"}
    assert set(search(client, LAN)) == EXPECTED[LAN]


def test_every_change_of_rights_reaches_the_next_search(
    client: TestClient, library: dict[str, uuid.UUID], session: Session
) -> None:
    """AC-10. Nothing is processed again: the chunks stay as they are."""
    chunks = set(session.scalars(select(DocumentChunk.id)))
    lan = auth(client, LAN)
    assert "MinhAn-all-1" in search(client, NAM)

    def change(name: str, **fields: object) -> None:
        response = client.patch(f"{URL}/{library[name]}", headers=lan, json=fields)
        assert response.status_code == 200, response.text

    change("MinhAn-all-1", classification=2)
    assert set(search(client, NAM)) == EXPECTED[NAM] - {"MinhAn-all-1"}
    change("MinhAn-all-1", classification=1)
    assert set(search(client, NAM)) == EXPECTED[NAM]

    change("MinhAn-HR-0", department_id=None)
    assert set(search(client, NAM)) == EXPECTED[NAM] | {"MinhAn-HR-0"}
    change("MinhAn-HR-0", department_id=str(get_user(session, LAN).department_id))
    assert set(search(client, NAM)) == EXPECTED[NAM]

    assert client.delete(f"{URL}/{library['MinhAn-all-0']}", headers=lan).status_code == 204
    assert set(search(client, NAM)) == EXPECTED[NAM] - {"MinhAn-all-0"}

    nam = get_user(session, NAM)
    nam.department_id = get_user(session, LAN).department_id
    session.commit()
    assert set(search(client, NAM)) == {"MinhAn-all-1", "MinhAn-HR-0", "MinhAn-HR-1"}

    assert set(session.scalars(select(DocumentChunk.id))) == chunks


def test_filters_never_reveal_hidden_documents(
    client: TestClient, library: dict[str, uuid.UUID], session: Session
) -> None:
    lan = get_user(session, LAN)
    sales = get_user(session, NAM).department_id

    def titles(**filters: object) -> set[str]:
        page = client.get(URL, headers=auth(client, LAN), params={"limit": 100, **filters}).json()
        assert page["total"] == len(page["items"])
        return {item["title"] for item in page["items"]}

    assert titles(department_id=lan.department_id) == {
        "MinhAn-HR-0",
        "MinhAn-HR-1",
        "MinhAn-HR-2",
    }
    assert titles(department_id=sales) == set()
    assert titles(status="ready") == EXPECTED[LAN]
    assert titles(status="failed") == set()


def test_audit_tells_hidden_from_missing(
    client: TestClient, library: dict[str, uuid.UUID], session: Session
) -> None:
    headers = auth(client, NAM)
    hidden, foreign, missing = library["MinhAn-HR-2"], library["HaiPhong-HR-0"], uuid.uuid4()

    for document_id in (hidden, foreign, missing):
        assert client.get(f"{URL}/{document_id}/file", headers=headers).status_code == 404

    events = session.scalars(select(AuditEvent).where(AuditEvent.action == "document.download"))
    # Another company's document looks missing even in the audit log.
    assert {event.resource_id: event.outcome for event in events} == {
        hidden: "denied",
        foreign: "failure",
        missing: "failure",
    }


def test_new_rights_change_the_list_at_once(
    client: TestClient, library: dict[str, uuid.UUID], session: Session
) -> None:
    headers = auth(client, NAM)
    get_user(session, NAM).clearance = 0
    session.commit()

    page = client.get(URL, headers=headers).json()

    assert {item["title"] for item in page["items"]} == {"MinhAn-all-0", "MinhAn-Sales-0"}


def test_deleted_document_is_gone_everywhere(
    client: TestClient, library: dict[str, uuid.UUID], session: Session
) -> None:
    headers = auth(client, LAN)
    document_id = library["MinhAn-HR-1"]
    files = len(list(client.app.state.storage._root.iterdir()))

    assert client.delete(f"{URL}/{document_id}", headers=headers).status_code == 204

    for method, url, body in requests_for(document_id).values():
        assert client.request(method, url, headers=headers, json=body).status_code == 404
    page = client.get(f"{URL}?limit=100", headers=headers).json()
    assert {item["title"] for item in page["items"]} == EXPECTED[LAN] - {"MinhAn-HR-1"}
    # Soft delete: the row and the file stay.
    assert session.scalar(select(func.count()).select_from(Document)) == 24
    assert len(list(client.app.state.storage._root.iterdir())) == files
