import unicodedata
import uuid
from typing import Annotated

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict

PageLimit = Annotated[int, Query(ge=1, le=100)]
PageOffset = Annotated[int, Query(ge=0, le=100_000)]


# macOS writes "ộ" as several characters. NFC makes equal text compare as equal.
Nfc = AfterValidator(lambda text: unicodedata.normalize("NFC", text))


class IdName(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str


class Page[T](BaseModel):
    items: list[T]
    total: int
