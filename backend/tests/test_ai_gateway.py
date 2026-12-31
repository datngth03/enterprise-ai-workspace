import json
import logging
import traceback
from collections.abc import Callable
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
from sqlalchemy import Connection, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.ai_gateway import contracts
from app.modules.ai_gateway.contracts import (
    EMBEDDING_DIMENSIONS,
    EmbeddingResult,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    ProviderError,
    Usage,
)
from app.modules.ai_gateway.models import AiRequest
from app.modules.ai_gateway.providers import retry
from app.modules.ai_gateway.providers.fake import FakeEmbeddings, FakeLLM
from app.modules.ai_gateway.providers.voyage import VoyageEmbeddings
from app.modules.ai_gateway.service import (
    AiGateway,
    Caller,
    Purpose,
    build_embedding_provider,
    build_llm_provider,
)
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
    monkeypatch.setattr(retry, "RETRY_AFTER_SECONDS", 0)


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


def lan_calls(connection: Connection) -> Caller:
    with open_session(connection) as session:
        lan = get_user(session, LAN)
        return Caller(lan.organization_id, lan.id)


def embed(connection: Connection, embeddings: Scripted, texts: list[str]) -> list[list[float]]:
    gateway = AiGateway(lambda: open_session(connection), embeddings, FakeLLM())
    return gateway.embed(
        texts, "document", purpose=Purpose.INDEX_DOCUMENT, caller=lan_calls(connection)
    )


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


# --- The gateway and a language model


class Answer(BaseModel):
    sufficient: bool
    days: int


class ScriptedLLM(FakeLLM):
    """Costs money like Claude, and ends the way the test says."""

    model = "claude-opus-5-6"
    usage = Usage(input_tokens=3000, output_tokens=700, cache_read_tokens=1000)

    def __init__(self, result: LLMResponse | Exception) -> None:
        self.result = result

    def generate(self, request: LLMRequest) -> LLMResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def says(text: str, stop_reason: str = "complete") -> ScriptedLLM:
    return ScriptedLLM(LLMResponse(text, stop_reason, ScriptedLLM.usage))


def generate(
    connection: Connection, llm: FakeLLM, schema: type[BaseModel] | None = None
) -> LLMResponse:
    gateway = AiGateway(lambda: open_session(connection), FakeEmbeddings(), llm)
    request = LLMRequest(
        system="Trả lời ngắn gọn.",
        messages=[LLMMessage("user", "Được nghỉ mấy ngày?")],
        max_output_tokens=2000,
        output_schema=schema,
    )
    caller = lan_calls(connection)
    return gateway.generate(request, purpose=Purpose.ANSWER_QUESTION, caller=caller)


@pytest.mark.usefixtures("demo_companies")
def test_answer_is_returned_and_its_cost_recorded(connection: Connection, session: Session) -> None:
    assert generate(connection, says("12 ngày")).text == "12 ngày"

    request = session.scalars(select(AiRequest)).one()
    assert (request.purpose, request.model) == ("answer_question", "claude-opus-5-6")
    assert (request.status, request.error_code) == ("success", None)
    assert (request.input_tokens, request.output_tokens, request.cache_read_tokens) == (
        3000,
        700,
        1000,
    )
    # 3,000 x $4 + 700 x $20 + 1,000 x $0.20, all per million
    assert request.cost_usd == Decimal("0.0262")


@pytest.mark.usefixtures("demo_companies")
def test_answer_with_a_schema_is_parsed(connection: Connection) -> None:
    response = generate(connection, says('{"sufficient": true, "days": 12}'), Answer)

    assert response.parsed == Answer(sufficient=True, days=12)


@pytest.mark.usefixtures("demo_companies")
def test_fake_llm_works_offline_and_for_free(connection: Connection, session: Session) -> None:
    assert generate(connection, FakeLLM()).text == "[fake answer] Được nghỉ mấy ngày?"
    assert session.scalars(select(AiRequest.cost_usd)).all() == [0]


@pytest.mark.usefixtures("demo_companies")
@pytest.mark.parametrize(
    ("text", "stop_reason", "code"),
    [
        ("", "refused", "ai_refused"),
        ('{"sufficient": tr', "truncated", "ai_output_truncated"),
        # Valid on its own, but the provider says that something went wrong.
        ('{"sufficient": true, "days": 12}', "invalid", "ai_invalid_output"),
        ("Mười hai ngày", "complete", "ai_invalid_output"),
        ('{"sufficient": true}', "complete", "ai_invalid_output"),
        ("", "complete", "ai_invalid_output"),
    ],
)
def test_useless_answer_is_an_error_and_still_costs_money(
    connection: Connection, session: Session, text: str, stop_reason: str, code: str
) -> None:
    with pytest.raises(ProviderError) as raised:
        generate(connection, says(text, stop_reason), Answer)

    assert (raised.value.code, raised.value.status_code) == (code, 502)
    request = session.scalars(select(AiRequest)).one()
    assert (request.status, request.error_code) == ("failure", code)
    assert request.cost_usd == Decimal("0.0262")


@pytest.mark.usefixtures("demo_companies")
def test_empty_answer_without_a_schema_is_an_error(connection: Connection) -> None:
    with pytest.raises(contracts.ProviderInvalidOutputError):
        generate(connection, says(" \n"))


@pytest.mark.usefixtures("demo_companies")
def test_bad_answer_is_not_repeated_in_the_error(connection: Connection) -> None:
    secret = " ".join(["Lương", "giám", "đốc"])  # tracebacks also show the lines of this test

    with pytest.raises(ProviderError) as raised:
        generate(connection, says(secret), Answer)

    assert secret not in "".join(traceback.format_exception(raised.value))


@pytest.mark.usefixtures("demo_companies")
def test_call_without_an_answer_is_recorded(connection: Connection, session: Session) -> None:
    with pytest.raises(contracts.ProviderUnavailableError):
        generate(connection, ScriptedLLM(contracts.ProviderUnavailableError()))

    request = session.scalars(select(AiRequest)).one()
    assert (request.status, request.error_code) == ("failure", "ai_unavailable")
    assert (request.input_tokens, request.output_tokens, request.cost_usd) == (None, None, None)


# --- Choosing a provider


def test_the_other_tests_use_only_free_providers(client: TestClient) -> None:
    gateway = client.app.state.ai_gateway

    assert isinstance(gateway._embeddings, FakeEmbeddings)
    assert isinstance(gateway._llm, FakeLLM)


def settings(**values: str | None) -> Settings:
    return Settings(
        _env_file=None, database_url="x", jwt_secret=JWT_SECRET, storage_dir="x", **values
    )


def test_provider_comes_from_the_settings() -> None:
    chosen = build_embedding_provider(settings(embedding_provider="voyage", voyage_api_key=KEY))

    assert isinstance(chosen, VoyageEmbeddings)
    assert isinstance(build_embedding_provider(settings()), FakeEmbeddings)
    assert isinstance(build_llm_provider(settings()), FakeLLM)
    assert KEY not in repr(settings(voyage_api_key=KEY, anthropic_api_key=KEY))


@pytest.mark.parametrize("key", [None, ""])
@pytest.mark.parametrize(
    ("choice", "provider", "key_name"),
    [
        ("embedding_provider", "voyage", "voyage_api_key"),
        ("llm_provider", "anthropic", "anthropic_api_key"),
    ],
)
def test_real_provider_without_a_key_does_not_start(
    choice: str, provider: str, key_name: str, key: str | None
) -> None:
    with pytest.raises(ValidationError, match=f"needs {key_name.upper()}"):
        settings(**{choice: provider, key_name: key})
