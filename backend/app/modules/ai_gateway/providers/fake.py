import math
import re
from collections.abc import Callable
from zlib import crc32

from app.modules.ai_gateway.contracts import (
    EMBEDDING_DIMENSIONS,
    EmbeddingKind,
    EmbeddingResult,
    LLMRequest,
    LLMResponse,
    Usage,
)


class FakeEmbeddings:
    """Free, offline and always the same. Texts that share words get similar vectors.

    It does not understand meaning: "nghỉ phép" and "ngày nghỉ hằng năm" are hardly related here.
    """

    name = "fake"
    model = "fake-words"

    def embed(self, texts: list[str], kind: EmbeddingKind) -> EmbeddingResult:
        words = [re.findall(r"\w+", text.lower()) for text in texts]
        return EmbeddingResult(
            vectors=[_count_words(item) for item in words], input_tokens=sum(map(len, words))
        )


def _count_words(words: list[str]) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for word in words or [""]:
        vector[crc32(word.encode()) % EMBEDDING_DIMENSIONS] += 1.0
    length = math.sqrt(sum(value * value for value in vector))
    return [value / length for value in vector]


def _repeat_question(request: LLMRequest) -> str:
    return f"[fake answer] {request.messages[-1].content}"


class FakeLLM:
    """Free, offline and always the same. It answers whatever the given function returns."""

    name = "fake"
    model = "fake-llm"

    def __init__(self, answer: Callable[[LLMRequest], str] = _repeat_question) -> None:
        self._answer = answer

    def generate(self, request: LLMRequest) -> LLMResponse:
        text = self._answer(request)
        sent = [request.system, *(message.content for message in request.messages)]
        usage = Usage(sum(len(part.split()) for part in sent), len(text.split()))
        return LLMResponse(text, "complete", usage)
