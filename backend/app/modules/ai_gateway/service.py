"""The only way to an AI provider. Every call is recorded, also the ones that fail."""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.ai_gateway.contracts import (
    EmbeddingKind,
    EmbeddingProvider,
    EmbeddingResult,
    ProviderError,
)
from app.modules.ai_gateway.models import AiRequest, Purpose
from app.modules.ai_gateway.providers.fake import FakeEmbeddings
from app.modules.ai_gateway.providers.voyage import VoyageEmbeddings

__all__ = ["AiGateway", "Caller", "Purpose", "build_embedding_provider"]

# Voyage accepts 1,000 texts and 320,000 tokens per request. Our chunks have a few hundred tokens.
TEXTS_PER_REQUEST = 128

# US dollars per million input tokens. Checked on 2026-12-31: https://docs.voyageai.com/docs/pricing
INPUT_PRICES = {"voyage-4": Decimal("0.06"), "fake-words": Decimal(0)}


@dataclass(frozen=True)
class Caller:
    """Whose request this is, for the bill."""

    organization_id: uuid.UUID
    user_id: uuid.UUID


class AiGateway:
    def __init__(self, open_session: Callable[[], Session], embeddings: EmbeddingProvider) -> None:
        self._open_session = open_session
        self._embeddings = embeddings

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
            vectors += self._embed_batch(batch, kind, purpose, caller).vectors
        return vectors

    def _embed_batch(
        self, texts: list[str], kind: EmbeddingKind, purpose: Purpose, caller: Caller
    ) -> EmbeddingResult:
        started = time.perf_counter()
        result: EmbeddingResult | None = None
        error_code: str | None = "unexpected_error"
        try:
            result = self._embeddings.embed(texts, kind)
            error_code = None
            return result
        except ProviderError as error:
            error_code = error.code
            raise
        finally:
            request = AiRequest(
                organization_id=caller.organization_id,
                user_id=caller.user_id,
                purpose=purpose,
                provider=self._embeddings.name,
                model=self._embeddings.model,
                input_tokens=result and result.input_tokens,
                cost_usd=result and _cost(self._embeddings.model, result.input_tokens),
                latency_ms=round((time.perf_counter() - started) * 1000),
                status="failure" if error_code else "success",
                error_code=error_code,
            )
            # Its own transaction: the money is spent even if the caller's work fails later.
            with self._open_session() as session:
                session.add(request)
                session.commit()


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "voyage":
        return VoyageEmbeddings(settings.voyage_api_key.get_secret_value())
    return FakeEmbeddings()


def _cost(model: str, input_tokens: int) -> Decimal:
    return INPUT_PRICES[model] * input_tokens / 1_000_000
