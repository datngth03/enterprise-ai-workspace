"""What the rest of the application knows about AI providers. No provider's name appears here."""

from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

from app.core.exceptions import AppError

EMBEDDING_DIMENSIONS = 1024

EmbeddingKind = Literal["query", "document"]


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    input_tokens: int


class EmbeddingProvider(Protocol):
    name: str
    model: str

    def embed(self, texts: list[str], kind: EmbeddingKind) -> EmbeddingResult:
        """One vector per text, in the same order. Raises a ProviderError."""
        ...


@dataclass(frozen=True)
class LLMMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class LLMRequest:
    system: str
    messages: list[LLMMessage]
    max_output_tokens: int  # also counts the tokens the model spends on thinking
    output_schema: type[BaseModel] | None = None  # asks for JSON of this shape


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # without the ones read from the cache
    output_tokens: int = 0
    cache_read_tokens: int = 0


StopReason = Literal["complete", "truncated", "refused", "invalid"]


@dataclass(frozen=True)
class LLMResponse:
    text: str
    stop_reason: StopReason
    usage: Usage
    parsed: BaseModel | None = None  # set by the gateway when the request has an output_schema


class LLMProvider(Protocol):
    name: str
    model: str

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Raises a ProviderError when there is no answer at all.

        An answer that cannot be used is still returned, with its stop_reason, because it costs
        money too. The gateway records it and then raises.
        """
        ...


class ProviderError(AppError):
    """Every provider fails in its own way. They all end up as one of the classes below."""


class ProviderTimeoutError(ProviderError):
    status_code = 503
    code = "ai_timeout"
    message = "The AI service took too long to answer"


class ProviderRateLimitedError(ProviderError):
    status_code = 503
    code = "ai_rate_limited"
    message = "The AI service is receiving too many requests, try again later"


class ProviderUnavailableError(ProviderError):
    status_code = 503
    code = "ai_unavailable"
    message = "The AI service is not available"


class ProviderRequestRejectedError(ProviderError):
    """A wrong key or a wrong request. Trying again would give the same answer."""

    status_code = 503
    code = "ai_request_rejected"
    message = "The AI service rejected the request, so the server's settings may be wrong"


class ProviderInvalidOutputError(ProviderError):
    status_code = 502
    code = "ai_invalid_output"
    message = "The AI service returned an answer that cannot be used"


class ProviderOutputTruncatedError(ProviderInvalidOutputError):
    """The answer did not fit in max_output_tokens."""

    code = "ai_output_truncated"
    message = "The AI service returned an incomplete answer"


class ProviderRefusedError(ProviderError):
    """The model declined to answer. This is a decision about the content, not a malfunction."""

    status_code = 502
    code = "ai_refused"
    message = "The AI model declined to answer this request"
