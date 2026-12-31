import logging
import unicodedata

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.modules.ai_gateway.contracts import EmbeddingResult, ProviderTimeoutError
from app.modules.ai_gateway.models import AiRequest
from app.modules.ai_gateway.providers.fake import FakeEmbeddings, FakeLLM
from app.modules.ai_gateway.service import AiGateway
from app.modules.auditing.models import AuditEvent
from app.modules.documents.models import DocumentChunk, DocumentVersion
from tests.helpers import LAN, NAM, auth, everything_logged, get_user, make_docx, make_pdf

pytestmark = pytest.mark.usefixtures("demo_companies")

URL = "/api/v1/knowledge/search"
HANDBOOK = make_pdf(
    [
        "Điều 1. Giờ làm việc\nNgười lao động làm việc từ 8 giờ đến 17 giờ.",
        "Điều 2. Nghỉ phép năm\nMỗi năm người lao động được nghỉ 12 ngày phép.",
    ]
)


def upload(client: TestClient, content: bytes, name: str, title: str, level: int = 1) -> str:
    response = client.post(
        "/api/v1/documents",
        headers=auth(client, LAN),
        files={"file": (name, content)},
        data={"title": title, "classification": str(level)},
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


def search(client: TestClient, query: str, email: str = NAM, **body: object) -> list[dict]:
    response = client.post(URL, headers=auth(client, email), json={"query": query} | body)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_best_passage_comes_first_with_its_source(client: TestClient) -> None:
    document_id = upload(client, HANDBOOK, "noi-quy.pdf", "Nội quy lao động")
    upload(client, make_docx("Bảng giá phần mềm quản lý kho"), "gia.docx", "Bảng giá")

    results = search(client, "người lao động được nghỉ phép bao nhiêu ngày")

    assert [item["heading"] for item in results] == [
        "Điều 2. Nghỉ phép năm",
        "Điều 1. Giờ làm việc",
        None,
    ]
    best = results[0]
    assert best.pop("chunk_id")
    assert 1 >= best.pop("score") > results[1]["score"] > results[2]["score"]
    assert best == {
        "document_id": document_id,
        "title": "Nội quy lao động",
        "file_name": "noi-quy.pdf",
        "heading": "Điều 2. Nghỉ phép năm",
        "page_from": 2,
        "page_to": 2,
        "content": "Điều 2. Nghỉ phép năm\nMỗi năm người lao động được nghỉ 12 ngày phép.",
    }
    assert len(search(client, "nghỉ phép", limit=1)) == 1


def test_question_typed_on_a_mac_finds_the_same(client: TestClient) -> None:
    upload(client, HANDBOOK, "noi-quy.pdf", "Nội quy lao động")
    query = "nghỉ phép năm"

    assert search(client, unicodedata.normalize("NFD", query)) == search(client, query)


@pytest.mark.parametrize(
    "change",
    [
        {"status": "processing"},
        {"status": "failed"},
        {"is_current": False},
        {"embedding_model": "voyage-4"},
    ],
    ids=str,
)
def test_what_is_not_ready_is_not_found(
    client: TestClient, session: Session, change: dict[str, object]
) -> None:
    upload(client, HANDBOOK, "noi-quy.pdf", "Nội quy lao động")
    table = DocumentChunk if "embedding_model" in change else DocumentVersion
    session.execute(update(table).values(**change))
    session.commit()

    assert search(client, "nghỉ phép năm") == []


def test_search_is_recorded_without_the_question(
    client: TestClient, session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    upload(client, HANDBOOK, "noi-quy.pdf", "Nội quy lao động")
    with caplog.at_level(logging.DEBUG):
        search(client, "lương của giám đốc")

    nam = get_user(session, NAM)
    event = session.scalars(select(AuditEvent).where(AuditEvent.actor_user_id == nam.id)).all()[-1]
    assert (event.action, event.outcome, event.detail) == (
        "knowledge.search",
        "success",
        {"results": 2},
    )
    request = session.scalars(select(AiRequest).where(AiRequest.user_id == nam.id)).one()
    assert (request.purpose, request.organization_id) == ("search", nam.organization_id)
    assert "giám đốc" not in everything_logged(caplog)


@pytest.mark.parametrize(
    "body",
    [{}, {"query": "  "}, {"query": "x" * 1001}, {"query": "a", "limit": 0}]
    + [{"query": "a", "limit": 21}, {"query": "a", "organization_id": "x"}],
    ids=lambda body: str(body)[:40],
)
def test_bad_requests_cost_nothing(client: TestClient, session: Session, body: dict) -> None:
    response = client.post(URL, headers=auth(client, NAM), json=body)

    assert response.status_code == 422
    assert session.scalar(select(func.count()).select_from(AiRequest)) == 0


def test_provider_failure_is_a_clear_503(client: TestClient, session: Session) -> None:
    class Broken(FakeEmbeddings):
        def embed(self, texts: list[str], kind: str) -> EmbeddingResult:
            raise ProviderTimeoutError

    client.app.state.ai_gateway = AiGateway(client.app.state.open_session, Broken(), FakeLLM())

    response = client.post(URL, headers=auth(client, NAM), json={"query": "nghỉ phép"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ai_timeout"
    assert session.scalars(select(AiRequest.error_code)).all() == ["ai_timeout"]


def test_no_database_connection_is_held_while_the_provider_works(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[Session] = []
    open_session = client.app.state.open_session

    def remember() -> Session:
        opened.append(open_session())
        return opened[-1]

    busy = []

    class Slow(FakeEmbeddings):
        def embed(self, texts: list[str], kind: str) -> EmbeddingResult:
            assert kind == "query"
            busy.append([session.in_transaction() for session in opened])
            return super().embed(texts, kind)

    client.app.state.ai_gateway = AiGateway(open_session, Slow(), FakeLLM())
    headers = auth(client, NAM)
    monkeypatch.setattr(client.app.state, "open_session", remember)

    client.post(URL, headers=headers, json={"query": "nghỉ phép"})

    assert busy == [[False]]
