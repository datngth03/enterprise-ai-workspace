"""What the rest of the application knows about AI providers. No provider's name appears here."""

from dataclasses import dataclass
from typing import Literal, Protocol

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
