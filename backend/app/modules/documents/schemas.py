import unicodedata
import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, model_validator

from app.core.security import AccessLevel
from app.modules.documents.models import DocumentStatus

Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00-\x1f]*$"
    ),
    # macOS writes "ộ" as several characters. NFC makes equal text compare as equal.
    AfterValidator(lambda text: unicodedata.normalize("NFC", text)),
]


class DocumentUpdate(BaseModel):
    """Only the fields that are sent change. A null department_id means the whole company."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    department_id: uuid.UUID | None = None
    classification: AccessLevel | None = None

    @model_validator(mode="after")
    def _only_the_department_may_be_null(self) -> Self:
        for name in ("title", "classification"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version_no: int
    file_name: str
    mime_type: str
    size_bytes: int
    status: DocumentStatus
    error_code: str | None
    page_count: int | None


class DocumentOut(BaseModel):
    id: uuid.UUID
    title: str
    department_id: uuid.UUID | None
    classification: AccessLevel
    created_by: uuid.UUID
    created_at: datetime
    current_version: VersionOut
