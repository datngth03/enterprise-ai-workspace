import uuid

from pydantic import BaseModel, ConfigDict


class IdName(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str


class Page[T](BaseModel):
    items: list[T]
    total: int
