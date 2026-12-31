import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.schemas import Nfc

Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000), Nfc
]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Question
    limit: int = Field(default=6, ge=1, le=20)


class SearchResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    file_name: str
    heading: str | None
    page_from: int | None
    page_to: int | None
    content: str
    score: float


class SearchResponse(BaseModel):
    items: list[SearchResult]
