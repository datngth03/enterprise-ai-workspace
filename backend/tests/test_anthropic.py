"""Claude without a network. In its own file, because loading the SDK takes several seconds."""

import json
import logging

import anthropic
import httpx2
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.modules.ai_gateway import contracts
from app.modules.ai_gateway.contracts import LLMMessage, LLMRequest, ProviderError, Usage
from app.modules.ai_gateway.providers import retry
from app.modules.ai_gateway.providers.anthropic import AnthropicLLM
from app.modules.ai_gateway.service import build_llm_provider
from tests.helpers import JWT_SECRET, everything_logged

KEY = "anthropic-test-key"
SECRET = "Khung lương trưởng nhóm"


class Answer(BaseModel):
    sufficient: bool
    quotes: list[str]


def answer(stop_reason: str = "end_turn", **usage: int) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-6",
            "content": [
                {"type": "thinking", "thinking": "", "signature": "x"},
                {"type": "text", "text": "Mười hai "},
                {"type": "text", "text": "ngày"},
            ],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 30, "output_tokens": 7} | usage,
        },
    )


def error(status: int, kind: str = "some_error") -> httpx2.Response:
    body = {"type": "error", "error": {"type": kind, "message": f"Bad text: {SECRET}"}}
    # The SDK would sleep for this hour if its own retries were on.
    return httpx2.Response(
        status, json=body, headers={"request-id": "req_1", "retry-after": "3600"}
    )


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(retry, "RETRY_AFTER_SECONDS", 0)


def provider(*answers: httpx2.Response | Exception) -> tuple[AnthropicLLM, list[httpx2.Request]]:
    requests: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        result = answers[len(requests) - 1]
        if isinstance(result, Exception):
            raise result
        return result

    client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle))
    return AnthropicLLM(KEY, client), requests


def ask(llm: AnthropicLLM, schema: type[BaseModel] | None = None) -> contracts.LLMResponse:
    return llm.generate(LLMRequest("Trả lời ngắn.", [LLMMessage("user", SECRET)], 2000, schema))


def test_request_and_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://somewhere.example")
    llm, requests = provider(answer(cache_read_input_tokens=5))

    response = ask(llm)

    assert (response.text, response.stop_reason) == ("Mười hai ngày", "complete")
    assert response.usage == Usage(input_tokens=30, output_tokens=7, cache_read_tokens=5)
    (request,) = requests
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "claude-opus-5-6",
        "max_tokens": 2000,
        "system": "Trả lời ngắn.",
        "messages": [{"role": "user", "content": SECRET}],
        "output_config": {"effort": "medium"},
    }


def test_schema_is_sent() -> None:
    llm, requests = provider(answer())

    ask(llm, Answer)

    output_format = json.loads(requests[0].content)["output_config"]["format"]
    assert output_format["type"] == "json_schema"
    assert output_format["schema"]["required"] == ["sufficient", "quotes"]
    assert output_format["schema"]["additionalProperties"] is False


@pytest.mark.parametrize(
    ("theirs", "ours"),
    [
        ("max_tokens", "truncated"),
        ("model_context_window_exceeded", "truncated"),
        ("refusal", "refused"),
        ("schema_enforcement_failed", "invalid"),
        ("tool_use", "invalid"),
        ("something_new", "invalid"),
    ],
)
def test_only_a_finished_answer_counts_as_complete(theirs: str, ours: str) -> None:
    llm, _ = provider(answer(theirs))

    response = ask(llm)

    assert response.stop_reason == ours
    assert response.usage.output_tokens == 7


@pytest.mark.parametrize("first", [error(429), error(529), httpx2.ConnectError("no route")])
def test_second_chance(first: httpx2.Response | Exception) -> None:
    llm, requests = provider(first, answer())

    assert ask(llm).stop_reason == "complete"
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("result", "expected", "calls"),
    [
        (httpx2.ReadTimeout("slow"), contracts.ProviderTimeoutError, 1),
        (error(504), contracts.ProviderTimeoutError, 1),
        (httpx2.ConnectError("no route"), contracts.ProviderUnavailableError, 2),
        (error(500), contracts.ProviderUnavailableError, 2),
        (error(529), contracts.ProviderUnavailableError, 2),
        (error(429), contracts.ProviderRateLimitedError, 2),
        (error(400), contracts.ProviderRequestRejectedError, 1),
        (error(401), contracts.ProviderRequestRejectedError, 1),
        (error(402), contracts.ProviderRequestRejectedError, 1),
        (httpx2.Response(200, text="<html>"), contracts.ProviderInvalidOutputError, 1),
        (httpx2.Response(200, json=[]), contracts.ProviderInvalidOutputError, 1),
        (httpx2.Response(200, json={}), contracts.ProviderInvalidOutputError, 1),
    ],
)
def test_every_failure_becomes_one_of_ours(
    result: httpx2.Response | Exception,
    expected: type[ProviderError],
    calls: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    llm, requests = provider(result, result)

    with caplog.at_level(logging.INFO), pytest.raises(ProviderError) as raised:
        ask(llm)

    assert type(raised.value) is expected
    assert len(requests) == calls
    logged = everything_logged(caplog)
    assert KEY not in logged
    assert SECRET not in logged


def test_refused_call_can_be_traced_at_the_provider(caplog: pytest.LogCaptureFixture) -> None:
    llm, _ = provider(error(401, "authentication_error"))

    with pytest.raises(ProviderError):
        ask(llm)

    (record,) = [item for item in caplog.records if item.message == "Anthropic refused"]
    assert record.fields == {
        "status": 401,
        "type": "authentication_error",
        "error_code": None,
        "provider_request_id": "req_1",
    }


def test_chosen_by_the_settings() -> None:
    settings = Settings(
        _env_file=None,
        database_url="x",
        jwt_secret=JWT_SECRET,
        storage_dir="x",
        llm_provider="anthropic",
        anthropic_api_key=KEY,
    )

    assert isinstance(build_llm_provider(settings), AnthropicLLM)
