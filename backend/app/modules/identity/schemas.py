import uuid

from pydantic import BaseModel, Field, SecretStr

from app.core.schemas import IdName
from app.core.security import AccessLevel
from app.modules.identity.models import Role


class LoginRequest(BaseModel):
    # One @ with something on both sides, no spaces or control characters.
    email: str = Field(max_length=254, pattern=r"^[^@\s\x00-\x1f]+@[^@\s\x00-\x1f]+$")
    password: SecretStr = Field(max_length=128)


class LoginResponse(BaseModel):
    access_token: str
    expires_in: int = Field(description="Seconds until the token expires")


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    organization: IdName
    department: IdName
    roles: list[Role]
    clearance: AccessLevel
