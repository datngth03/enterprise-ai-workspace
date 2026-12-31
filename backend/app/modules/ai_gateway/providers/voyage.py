"""Voyage AI embeddings. API reference: https://docs.voyageai.com/reference/embeddings-api

Plain HTTP on purpose: the official SDK installs 38 packages, and this needs one endpoint.
"""

import logging
import time

import httpx

from app.modules.ai_gateway.contracts import (
    EMBEDDING_DIMENSIONS,
    EmbeddingKind,
    EmbeddingResult,
    ProviderInvalidOutputError,
    ProviderRateLimitedError,
    ProviderRequestRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 25
RETRY_AFTER_SECONDS = 1.0


class VoyageEmbeddings:
    name = "voyage"
    model = "voyage-4"

    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            base_url="https://api.voyageai.com",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=TIMEOUT_SECONDS,
            transport=transport,
        )

    def embed(self, texts: list[str], kind: EmbeddingKind) -> EmbeddingResult:
        body = {
            "model": self.model,
            "input": texts,
            "input_type": kind,
            "output_dimension": EMBEDDING_DIMENSIONS,
            "truncation": False,  # an error is better than silently searching half a text
        }
        try:
            response = self._post(body)
        except (ProviderRateLimitedError, ProviderUnavailableError):
            time.sleep(RETRY_AFTER_SECONDS)
            response = self._post(body)
        return _read(response, expected=len(texts))

    def _post(self, body: dict[str, object]) -> httpx.Response:
        try:
            response = self._client.post("/v1/embeddings", json=body)
        except httpx.TimeoutException as error:
            raise ProviderTimeoutError from error
        except httpx.TransportError as error:
            raise ProviderUnavailableError from error
        if response.is_success:
            return response

        # Only the number: the body of an error may repeat what we sent.
        logger.warning("Voyage refused", extra={"fields": {"status": response.status_code}})
        if response.status_code == 429:
            raise ProviderRateLimitedError
        if response.status_code >= 500:
            raise ProviderUnavailableError
        raise ProviderRequestRejectedError


def _read(response: httpx.Response, expected: int) -> EmbeddingResult:
    try:
        payload = response.json()
        items = sorted(payload["data"], key=lambda item: item["index"])
        vectors = [[float(value) for value in item["embedding"]] for item in items]
        tokens = int(payload["usage"]["total_tokens"])
    except (ValueError, KeyError, TypeError) as error:
        raise ProviderInvalidOutputError from error
    if len(vectors) != expected or any(len(item) != EMBEDDING_DIMENSIONS for item in vectors):
        raise ProviderInvalidOutputError
    return EmbeddingResult(vectors, tokens)
