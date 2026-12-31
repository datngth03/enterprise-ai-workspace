import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.ai_gateway.contracts import (
    EmbeddingResult,
    ProviderError,
    ProviderRateLimitedError,
)
from app.modules.ai_gateway.models import AiRequest
from app.modules.ai_gateway.providers.fake import FakeEmbeddings, FakeLLM
from app.modules.ai_gateway.service import AiGateway
from app.modules.auditing.models import AuditEvent
from app.modules.documents import processing, service
from app.modules.documents.models import Document, DocumentChunk, DocumentVersion
from app.modules.identity.service import load_auth_context
from tests.helpers import DOCX, LAN, LEAVE, PDF, SCAN, auth, get_user, make_pdf

pytestmark = pytest.mark.usefixtures("demo_companies")

URL = "/api/v1/documents"


def upload(client: TestClient, content: bytes = PDF, classification: int = 1) -> str:
    """Return the document's URL. The test client waits until the processing is done."""
    response = client.post(
        URL,
        headers=auth(client, LAN),
        files={"file": ("a.docx" if content[:2] == b"PK" else "a.pdf", content)},
        data={"title": "Nội quy", "classification": str(classification)},
    )
    assert response.status_code == 202, response.text
    assert response.json()["current_version"]["status"] == "uploaded"
    return f"{URL}/{response.json()['id']}"


def state(client: TestClient, url: str) -> tuple[str, str | None, int | None]:
    version = client.get(url, headers=auth(client, LAN)).json()["current_version"]
    return version["status"], version["error_code"], version["page_count"]


def chunks(session: Session) -> list[tuple]:
    session.expire_all()
    return [
        (chunk.ordinal, chunk.page_from, chunk.page_to, chunk.heading, chunk.content)
        for chunk in session.scalars(select(DocumentChunk).order_by(DocumentChunk.ordinal))
    ]


def run_again(client: TestClient, version_id: uuid.UUID) -> None:
    state = client.app.state
    processing.process_version(state.open_session, state.storage, state.ai_gateway, version_id)


def url_of_only_document(session: Session) -> str:
    return f"{URL}/{session.scalars(select(Document.id)).one()}"


def crash(*_: object) -> None:
    raise RuntimeError("out of memory")


HEADING = LEAVE.splitlines()[0]


def test_upload_ends_with_chunks(client: TestClient, session: Session) -> None:
    url = upload(client, make_pdf(["", LEAVE, LEAVE.replace("5", "6")]))

    assert state(client, url) == ("ready", None, 3)
    other = LEAVE.replace("5", "6")
    assert chunks(session) == [
        (1, 2, 2, HEADING, LEAVE),
        (2, 3, 3, other.splitlines()[0], other),
    ]
    assert session.scalars(select(DocumentChunk.organization_id)).first() == (
        get_user(session, LAN).organization_id
    )


def test_docx_has_headings_instead_of_pages(client: TestClient, session: Session) -> None:
    url = upload(client, DOCX)

    assert state(client, url) == ("ready", None, None)
    assert chunks(session) == [(1, None, None, HEADING, LEAVE)]


def test_scan_fails_with_a_clear_code(client: TestClient, session: Session) -> None:
    url = upload(client, SCAN)

    assert state(client, url) == ("failed", "no_text_layer", None)
    assert chunks(session) == []


def test_crash_then_reprocess(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(processing, "extract_text", crash)
        url = upload(client)
    assert state(client, url) == ("failed", "processing_failed", None)

    response = client.post(f"{url}/reprocess", headers=auth(client, LAN))

    assert response.status_code == 202
    assert response.json()["current_version"]["status"] == "uploaded"
    assert response.json()["current_version"]["error_code"] is None
    assert state(client, url) == ("ready", None, 1)
    assert len(chunks(session)) == 1
    events = session.scalars(select(AuditEvent).where(AuditEvent.action == "document.reprocess"))
    assert [event.outcome for event in events] == ["success"]


@pytest.mark.parametrize(
    ("status", "minutes", "expected"),
    [
        ("ready", 60, 409),
        ("processing", 9, 409),
        ("processing", 11, 202),
        ("uploaded", 9, 409),
        ("uploaded", 11, 202),
    ],
)
def test_only_failed_or_stuck_documents_are_reprocessed(
    client: TestClient, session: Session, status: str, minutes: int, expected: int
) -> None:
    url = upload(client)
    then = datetime.now(UTC) - timedelta(minutes=minutes)
    started = None if status == "uploaded" else then
    session.execute(
        update(DocumentVersion).values(
            status=status, created_at=then, processing_started_at=started
        )
    )
    session.commit()

    response = client.post(f"{url}/reprocess", headers=auth(client, LAN))

    assert response.status_code == expected
    if expected == 409:
        assert response.json()["error"]["code"] == "document_not_reprocessable"
    else:
        assert state(client, url)[0] == "ready"
        assert len(chunks(session)) == 1  # replaced, not added


def test_restricted_text_is_never_stored_as_chunks(client: TestClient, session: Session) -> None:
    get_user(session, LAN).clearance = 3
    session.commit()

    url = upload(client, classification=3)
    assert state(client, url) == ("ready", None, 1)
    assert chunks(session) == []

    # A new title changes nothing. A lower classification makes the document searchable.
    client.patch(url, headers=auth(client, LAN), json={"title": "Khung lương"})
    assert chunks(session) == []
    response = client.patch(url, headers=auth(client, LAN), json={"classification": 2})
    assert response.json()["current_version"]["status"] == "uploaded"
    assert state(client, url) == ("ready", None, 1)
    assert len(chunks(session)) == 1


def test_a_run_that_was_replaced_saves_nothing(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    extract = processing.extract_text

    def slow(*args: object) -> object:
        # Meanwhile somebody restarts the document, and that second run finishes first.
        monkeypatch.setattr(processing, "extract_text", extract)
        version_id = session.scalar(select(DocumentVersion.id))
        session.execute(update(DocumentVersion).values(status="uploaded"))
        session.commit()
        run_again(client, version_id)
        session.execute(update(DocumentChunk).values(content="from the second run"))
        session.commit()
        return extract(*args)

    monkeypatch.setattr(processing, "extract_text", slow)
    url = upload(client)

    assert state(client, url) == ("ready", None, 1)
    assert [chunk[-1] for chunk in chunks(session)] == ["from the second run"]


def test_an_old_run_cannot_finish_the_work_of_a_newer_one(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    extract = processing.extract_text

    def slow(*args: object) -> object:
        session.execute(update(DocumentVersion).values(status="uploaded"))
        assert processing._claim(session, session.scalar(select(DocumentVersion.id)))
        session.commit()
        return extract(*args)

    monkeypatch.setattr(processing, "extract_text", slow)
    url = upload(client)

    assert state(client, url)[0] == "processing"  # the newer run is still working
    assert chunks(session) == []


def test_two_runs_cannot_take_the_same_version(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload(client)
    monkeypatch.setattr(processing, "extract_text", crash)

    version_id = session.scalar(select(DocumentVersion.id))
    run_again(client, version_id)

    session.expire_all()
    assert session.scalar(select(DocumentVersion.status)) == "ready"


def test_waiting_for_processing_costs_no_connection_and_no_request_time(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    opened: list[Session] = []
    open_session = client.app.state.open_session

    def remember() -> Session:
        opened.append(open_session())
        return opened[-1]

    monkeypatch.setattr(client.app.state, "open_session", remember)
    busy = []

    def slow(*_: object) -> None:
        busy.extend(session for session in opened if session.in_transaction())
        time.sleep(0.5)
        crash()

    monkeypatch.setattr(processing, "extract_text", slow)
    headers = auth(client, LAN)
    with caplog.at_level(logging.INFO):
        client.post(
            URL,
            headers=headers,
            files={"file": ("a.pdf", PDF)},
            data={"title": "Nội quy", "classification": "1"},
        )

    assert len(opened) >= 3
    assert busy == []
    durations = {
        record.message: record.fields["duration_ms"]
        for record in caplog.records
        if record.message in ("Request finished", "Document processed")
    }
    assert durations["Document processed"] >= 500 > durations["Request finished"]


# --- Embedding


class SpyEmbeddings(FakeEmbeddings):
    """Remembers what was sent, and what state the application was in."""

    def __init__(self, error: type[ProviderError] | None = None) -> None:
        self.texts: list[str] = []
        self.error = error

    def embed(self, texts: list[str], kind: str) -> EmbeddingResult:
        assert kind == "document"
        self.texts += texts
        if self.error:
            raise self.error
        return super().embed(texts, kind)


def use_provider(client: TestClient, provider: FakeEmbeddings) -> None:
    client.app.state.ai_gateway = AiGateway(client.app.state.open_session, provider, FakeLLM())


def test_every_chunk_gets_a_vector_of_its_titles_and_text(
    client: TestClient, session: Session
) -> None:
    spy = SpyEmbeddings()
    use_provider(client, spy)

    upload(client)

    assert spy.texts == [f"Nội quy\n{HEADING}\n{LEAVE}"]
    chunk = session.scalars(select(DocumentChunk)).one()
    assert chunk.embedding_model == "fake-words"
    assert list(chunk.embedding) == pytest.approx(spy.embed(spy.texts, "document").vectors[0])
    request = session.scalars(select(AiRequest)).one()
    assert (request.purpose, request.status) == ("index_document", "success")
    assert request.user_id == get_user(session, LAN).id


def test_restricted_text_is_never_sent_to_a_provider(client: TestClient, session: Session) -> None:
    get_user(session, LAN).clearance = 3
    session.commit()
    spy = SpyEmbeddings()
    use_provider(client, spy)

    upload(client, classification=3)

    assert spy.texts == []
    assert session.scalars(select(AiRequest)).all() == []


def test_document_that_becomes_restricted_while_it_is_read_is_not_sent(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    extract = processing.extract_text

    def slow(*args: object) -> object:
        session.execute(update(Document).values(classification=3))
        session.commit()
        return extract(*args)

    monkeypatch.setattr(processing, "extract_text", slow)
    spy = SpyEmbeddings()
    use_provider(client, spy)

    upload(client)

    assert spy.texts == []
    assert chunks(session) == []


def test_deleted_document_is_not_sent(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    extract = processing.extract_text

    def slow(*args: object) -> object:
        # The owner deletes the document after its processing has started.
        assert client.delete(url_of_only_document(session), headers=headers).status_code == 204
        return extract(*args)

    headers = auth(client, LAN)
    monkeypatch.setattr(processing, "extract_text", slow)
    spy = SpyEmbeddings()
    use_provider(client, spy)

    upload(client)

    assert spy.texts == []
    assert session.scalars(select(AiRequest)).all() == []
    assert chunks(session) == []


def test_document_deleted_while_the_provider_works_keeps_no_chunks(
    client: TestClient, session: Session
) -> None:
    headers = auth(client, LAN)

    class Slow(FakeEmbeddings):
        def embed(self, texts: list[str], kind: str) -> EmbeddingResult:
            assert client.delete(url_of_only_document(session), headers=headers).status_code == 204
            return super().embed(texts, kind)

    use_provider(client, Slow())

    upload(client)

    assert chunks(session) == []


def test_new_title_gives_new_vectors(client: TestClient, session: Session) -> None:
    spy = SpyEmbeddings()
    use_provider(client, spy)
    url = upload(client)
    spy.texts.clear()

    response = client.patch(url, headers=auth(client, LAN), json={"title": "Sổ tay an toàn"})

    assert response.json()["current_version"]["status"] == "uploaded"
    assert state(client, url) == ("ready", None, 1)
    assert spy.texts == [f"Sổ tay an toàn\n{HEADING}\n{LEAVE}"]
    session.expire_all()
    chunk = session.scalars(select(DocumentChunk)).one()  # replaced, not added
    assert list(chunk.embedding) == pytest.approx(spy.embed(spy.texts, "document").vectors[0])


@pytest.mark.parametrize(
    "body",
    [{"title": "Nội quy"}, {"classification": 0}, {"department_id": None}],
    ids=["same title", "classification", "department"],
)
def test_other_changes_cost_nothing(client: TestClient, body: dict[str, object]) -> None:
    spy = SpyEmbeddings()
    use_provider(client, spy)
    url = upload(client)
    spy.texts.clear()

    response = client.patch(url, headers=auth(client, LAN), json=body)

    assert response.json()["current_version"]["status"] == "ready"
    assert spy.texts == []


def test_title_changed_during_processing_is_not_lost(client: TestClient, session: Session) -> None:
    lan = load_auth_context(session, get_user(session, LAN).id)
    sent: list[str] = []

    class Slow(FakeEmbeddings):
        def embed(self, texts: list[str], kind: str) -> EmbeddingResult:
            if not sent:  # this run has already read the old title
                document_id = session.scalars(select(Document.id)).one()
                service.update_document(session, lan, document_id, {"title": "Mới"})
            sent.extend(texts)
            return super().embed(texts, kind)

    use_provider(client, Slow())

    url = upload(client)
    assert state(client, url)[0] == "uploaded"  # the first run may not finish with old vectors
    assert chunks(session) == []

    run_again(client, session.scalar(select(DocumentVersion.id)))
    assert [text.splitlines()[0] for text in sent] == ["Nội quy", "Mới"]
    assert state(client, url)[0] == "ready"
    assert len(chunks(session)) == 1


def test_provider_failure_can_be_repaired(client: TestClient, session: Session) -> None:
    use_provider(client, SpyEmbeddings(error=ProviderRateLimitedError))
    url = upload(client)
    assert state(client, url)[:2] == ("failed", "ai_rate_limited")
    assert chunks(session) == []

    use_provider(client, FakeEmbeddings())
    assert client.post(f"{url}/reprocess", headers=auth(client, LAN)).status_code == 202

    assert state(client, url) == ("ready", None, 1)
    statuses = session.scalars(select(AiRequest.status).order_by(AiRequest.status))
    assert list(statuses) == ["failure", "success"]


def test_vectors_of_another_model_can_be_replaced(client: TestClient, session: Session) -> None:
    url = upload(client)
    assert client.post(f"{url}/reprocess", headers=auth(client, LAN)).status_code == 409

    newer = FakeEmbeddings()
    newer.model = "voyage-4"
    use_provider(client, newer)
    assert client.post(f"{url}/reprocess", headers=auth(client, LAN)).status_code == 202

    session.expire_all()
    assert session.scalars(select(DocumentChunk.embedding_model)).all() == ["voyage-4"]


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
            busy.append([session.in_transaction() for session in opened])
            return super().embed(texts, kind)

    monkeypatch.setattr(client.app.state, "open_session", remember)
    use_provider(client, Slow())

    upload(client)

    assert len(busy) == 1
    assert len(busy[0]) >= 3
    assert not any(busy[0])
