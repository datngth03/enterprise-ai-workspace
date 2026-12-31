import json
import logging
from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import Connection, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.ai_gateway import contracts
from app.modules.ai_gateway.contracts import EMBEDDING_DIMENSIONS, EmbeddingResult, ProviderError
from app.modules.ai_gateway.models import AiRequest
from app.modules.ai_gateway.providers import voyage
from app.modules.ai_gateway.providers.fake import FakeEmbeddings
from app.modules.ai_gateway.providers.voyage import VoyageEmbeddings
from app.modules.ai_gateway.service import AiGateway, Caller, Purpose, build_embedding_provider
from tests.conftest import open_session
from tests.helpers import JWT_SECRET, LAN, everything_logged, get_user

KEY = "voyage-test-key"

# --- The fake provider


def test_fake_finds_shared_words() -> None:
    texts = ["nghỉ phép năm", "Nghỉ phép: 12 ngày!", "bảng giá sản phẩm", "???"]
    query, near, far, empty = FakeEmbeddings().embed(texts, "document").vectors

    def similarity(left: list[float], right: list[float]) -> float:
        return sum(a * b for a, b in zip(left, right, strict=True))

    assert similarity(query, near) > similarity(query, far) + 0.3
    assert similarity(query, query) == pytest.approx(1)
    assert similarity(empty, empty) == pytest.approx(1)  # never a vector of zeros


# --- Voyage, without a network


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voyage, "RETRY_AFTER_SECONDS", 0)


def answer(count: int, dimensions: int = EMBEDDING_DIMENSIONS) -> httpx.Response:
    # In the wrong order, because the API promises an index and not an order.
    data = [{"index": i, "embedding": [i] * dimensions} for i in reversed(range(count))]
    return httpx.Response(200, json={"data": data, "usage": {"total_tokens": 7}})


def provider(*answers: httpx.Response | Exception) -> tuple[VoyageEmbeddings, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        result = answers[len(requests) - 1]
        if isinstance(result, Exception):
            raise result
        return result

    return VoyageEmbeddings(KEY, httpx.MockTransport(handle)), requests


def test_voyage_request_and_answer() -> None:
    embeddings, requests = provider(answer(2))

    result = embeddings.embed(["một", "hai"], "query")

    assert [vector[0] for vector in result.vectors] == [0.0, 1.0]
    assert result.input_tokens == 7
    (request,) = requests
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "voyage-4",
        "input": ["một", "hai"],
        "input_type": "query",
        "output_dimension": 1024,
        "truncation": False,
    }


@pytest.mark.parametrize(
    "first", [httpx.Response(429), httpx.Response(503), httpx.ConnectError("no route")]
)
def test_voyage_gets_a_second_chance(first: httpx.Response | Exception) -> None:
    embeddings, requests = provider(first, answer(1))

    assert len(embeddings.embed(["a"], "query").vectors) == 1
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("result", "error", "calls"),
    [
        (httpx.Response(429), contracts.ProviderRateLimitedError, 2),
        (httpx.Response(500), contracts.ProviderUnavailableError, 2),
        (httpx.ConnectError("no route"), contracts.ProviderUnavailableError, 2),
        (httpx.ReadTimeout("slow"), contracts.ProviderTimeoutError, 1),
        (httpx.Response(401, json={"detail": KEY}), contracts.ProviderRequestRejectedError, 1),
        (httpx.Response(400), contracts.ProviderRequestRejectedError, 1),
        (httpx.Response(200, text="<html>"), contracts.ProviderInvalidOutputError, 1),
        (httpx.Response(200, json={"data": []}), contracts.ProviderInvalidOutputError, 1),
        (httpx.Response(200, json=[]), contracts.ProviderInvalidOutputError, 1),
        (answer(2), contracts.ProviderInvalidOutputError, 1),
        (answer(1, dimensions=512), contracts.ProviderInvalidOutputError, 1),
    ],
)
def test_every_voyage_failure_becomes_one_of_ours(
    result: httpx.Response | Exception,
    error: type[ProviderError],
    calls: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    embeddings, requests = provider(result, result)

    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderError) as raised:
        embeddings.embed(["Khung lương"], "document")

    assert type(raised.value) is error
    assert len(requests) == calls
    logged = everything_logged(caplog)
    assert KEY not in logged
    assert "Khung lương" not in logged


# --- The gateway


class Scripted(FakeEmbeddings):
    """Costs money like voyage-4, and does what the test says."""

    model = "voyage-4"

    def __init__(self, act: Callable[[int], None] = lambda _: None) -> None:
        self.act = act
        self.batches: list[int] = []

    def embed(self, texts: list[str], kind: str) -> EmbeddingResult:
        self.batches.append(len(texts))
        self.act(len(self.batches))
        return EmbeddingResult(super().embed(texts, kind).vectors, input_tokens=1_000_000)


def embed(connection: Connection, embeddings: Scripted, texts: list[str]) -> list[list[float]]:
    with open_session(connection) as session:
        lan = get_user(session, LAN)
        caller = Caller(lan.organization_id, lan.id)
    gateway = AiGateway(lambda: open_session(connection), embeddings)
    return gateway.embed(texts, "document", purpose=Purpose.INDEX_DOCUMENT, caller=caller)


@pytest.mark.usefixtures("demo_companies")
def test_large_jobs_are_split_and_every_call_is_recorded(
    connection: Connection, session: Session
) -> None:
    texts = [f"đoạn {i}" for i in range(300)]
    embeddings = Scripted()

    vectors = embed(connection, embeddings, texts)

    assert embeddings.batches == [128, 128, 44]
    assert vectors == FakeEmbeddings().embed(texts, "document").vectors  # still in order
    requests = session.scalars(select(AiRequest)).all()
    assert len(requests) == 3
    assert {(item.provider, item.model, item.status) for item in requests} == {
        ("fake", "voyage-4", "success")
    }
    assert {item.cost_usd for item in requests} == {Decimal("0.06")}
    assert {item.user_id for item in requests} == {get_user(session, LAN).id}


@pytest.mark.usefixtures("demo_companies")
@pytest.mark.parametrize(
    ("error", "code"),
    [(contracts.ProviderTimeoutError, "ai_timeout"), (RuntimeError, "unexpected_error")],
)
def test_failed_calls_are_recorded_too(
    connection: Connection, session: Session, error: type[Exception], code: str
) -> None:
    def fail_second(call: int) -> None:
        if call == 2:
            raise error

    with pytest.raises(error):
        embed(connection, Scripted(fail_second), ["a"] * 200)

    requests = session.scalars(select(AiRequest).order_by(AiRequest.status)).all()
    assert [(item.status, item.error_code, item.cost_usd) for item in requests] == [
        ("failure", code, None),
        ("success", None, Decimal("0.06")),
    ]


# --- Choosing a provider


def settings(**values: str) -> Settings:
    return Settings(
        _env_file=None, database_url="x", jwt_secret=JWT_SECRET, storage_dir="x", **values
    )


def test_provider_comes_from_the_settings() -> None:
    chosen = build_embedding_provider(settings(embedding_provider="voyage", voyage_api_key=KEY))

    assert isinstance(chosen, VoyageEmbeddings)
    assert isinstance(build_embedding_provider(settings()), FakeEmbeddings)
    assert KEY not in repr(settings(voyage_api_key=KEY))


@pytest.mark.parametrize("key", [{}, {"voyage_api_key": ""}])
def test_voyage_without_a_key_does_not_start(key: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="needs VOYAGE_API_KEY"):
        settings(embedding_provider="voyage", **key)
