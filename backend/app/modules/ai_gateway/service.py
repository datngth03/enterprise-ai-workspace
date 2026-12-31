"""The only way to an AI provider. Every call is recorded, also the ones that fail."""

import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.ai_gateway.contracts import (
    EmbeddingKind,
    EmbeddingProvider,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderError,
    ProviderInvalidOutputError,
    ProviderOutputTruncatedError,
    ProviderRefusedError,
    Usage,
)
from app.modules.ai_gateway.models import AiRequest, Purpose
from app.modules.ai_gateway.providers.fake import FakeEmbeddings, FakeLLM
from app.modules.ai_gateway.providers.voyage import VoyageEmbeddings

__all__ = [
    "AiGateway",
    "Caller",
    "Purpose",
    "build_embedding_provider",
    "build_llm_provider",
]

# Voyage accepts 1,000 texts and 320,000 tokens per request. Our chunks have a few hundred tokens.
TEXTS_PER_REQUEST = 128


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: Decimal
    output: Decimal = Decimal(0)
    cache_read: Decimal = Decimal(0)


# Checked on 2026-12-31:
# https://docs.voyageai.com/docs/pricing
# https://platform.claude.com/docs/en/about-claude/pricing
PRICES = {
    "voyage-4": Price(Decimal("0.06")),
    "claude-opus-5-6": Price(Decimal(4), output=Decimal(20), cache_read=Decimal("0.20")),
    "fake-words": Price(Decimal(0)),
    "fake-llm": Price(Decimal(0)),
}


@dataclass(frozen=True)
class Caller:
    """Whose request this is, for the bill."""

    organization_id: uuid.UUID
    user_id: uuid.UUID


class AiGateway:
    def __init__(
        self,
        open_session: Callable[[], Session],
        embeddings: EmbeddingProvider,
        llm: LLMProvider,
    ) -> None:
        self._open_session = open_session
        self._embeddings = embeddings
        self._llm = llm

    @property
    def embedding_model(self) -> str:
        """Vectors of different models cannot be compared, so store this next to every vector."""
        return self._embeddings.model

    def embed(
        self, texts: list[str], kind: EmbeddingKind, *, purpose: Purpose, caller: Caller
    ) -> list[list[float]]:
        """Raises a ProviderError. Do not hold a database session open while calling this."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), TEXTS_PER_REQUEST):
            batch = texts[start : start + TEXTS_PER_REQUEST]
            with self._recorded(self._embeddings, purpose, caller) as call:
                result = self._embeddings.embed(batch, kind)
                call.usage = Usage(result.input_tokens)
            vectors += result.vectors
        return vectors

    def generate(self, request: LLMRequest, *, purpose: Purpose, caller: Caller) -> LLMResponse:
        """A complete answer, or a ProviderError. Do not hold a database session open meanwhile."""
        with self._recorded(self._llm, purpose, caller) as call:
            response = self._llm.generate(request)
            call.usage = response.usage  # before the check: a useless answer costs money too
            return _check(request, response)

    @contextmanager
    def _recorded(
        self, provider: EmbeddingProvider | LLMProvider, purpose: Purpose, caller: Caller
    ) -> Iterator["_Call"]:
        """Writes one ai_request for the call made inside the with block, however it ends."""
        call = _Call()
        started = time.perf_counter()
        error_code: str | None = "unexpected_error"
        try:
            yield call
            error_code = None
        except ProviderError as error:
            error_code = error.code
            raise
        finally:
            usage = call.usage
            request = AiRequest(
                organization_id=caller.organization_id,
                user_id=caller.user_id,
                purpose=purpose,
                provider=provider.name,
                model=provider.model,
                input_tokens=usage and usage.input_tokens,
                output_tokens=usage and usage.output_tokens,
                cache_read_tokens=usage and usage.cache_read_tokens,
                cost_usd=usage and _cost(provider.model, usage),
                latency_ms=round((time.perf_counter() - started) * 1000),
                status="failure" if error_code else "success",
                error_code=error_code,
            )
            # Its own transaction: the money is spent even if the caller's work fails later.
            with self._open_session() as session:
                session.add(request)
                session.commit()


@dataclass
class _Call:
    usage: Usage | None = None  # stays empty when the provider never answered


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "voyage":
        return VoyageEmbeddings(settings.voyage_api_key.get_secret_value())
    return FakeEmbeddings()


def build_llm_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "anthropic":
        # Not at the top of the file: loading this SDK takes several seconds.
        from app.modules.ai_gateway.providers.anthropic import AnthropicLLM

        return AnthropicLLM(settings.anthropic_api_key.get_secret_value())
    return FakeLLM()


def _check(request: LLMRequest, response: LLMResponse) -> LLMResponse:
    if response.stop_reason == "refused":
        raise ProviderRefusedError
    if response.stop_reason == "truncated":
        raise ProviderOutputTruncatedError
    if response.stop_reason != "complete" or not response.text.strip():
        raise ProviderInvalidOutputError
    if request.output_schema is None:
        return response
    try:
        return replace(response, parsed=request.output_schema.model_validate_json(response.text))
    except ValidationError:
        # "from None": the validation error repeats the model's answer, and errors get logged.
        raise ProviderInvalidOutputError from None


def _cost(model: str, usage: Usage) -> Decimal:
    price = PRICES[model]
    return (
        price.input * usage.input_tokens
        + price.output * usage.output_tokens
        + price.cache_read * usage.cache_read_tokens
    ) / 1_000_000
