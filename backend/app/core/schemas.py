import uuid
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, ConfigDict

PageLimit = Annotated[int, Query(ge=1, le=100)]
PageOffset = Annotated[int, Query(ge=0, le=100_000)]


class IdName(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str


class Page[T](BaseModel):
    items: list[T]
    total: int
