"""Who is calling, and what they may do. Every module takes its AuthContext from here."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.database import SessionDep
from app.core.security import AccessLevel, read_access_token


class Permission(StrEnum):
    DOCUMENT_READ = "document.read"
    DOCUMENT_UPLOAD = "document.upload"
    DOCUMENT_MANAGE = "document.manage"
    KNOWLEDGE_ASK = "knowledge.ask"
    USER_MANAGE = "user.manage"
    AUDIT_READ = "audit.read"
    USAGE_READ = "usage.read"


@dataclass(frozen=True)
class AuthContext:
    user_id: uuid.UUID
    organization_id: uuid.UUID
    department_id: uuid.UUID
    clearance: AccessLevel
    permissions: frozenset[Permission]


_bearer = HTTPBearer(auto_error=False)


def get_auth_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: SessionDep,
) -> AuthContext:
    context = None
    if credentials:
        secret = request.app.state.settings.jwt_secret.get_secret_value()
        user_id = read_access_token(credentials.credentials, secret)
        if user_id:
            # main.py plugs in the identity module here, because core may not import modules.
            context = request.app.state.load_auth_context(session, user_id)
    if context is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return context


CurrentUser = Annotated[AuthContext, Depends(get_auth_context)]


def require(permission: Permission) -> Callable[[AuthContext], AuthContext]:
    """Dependency for endpoints that need a permission: Depends(require(Permission.X))."""

    def check(context: CurrentUser) -> AuthContext:
        if permission not in context.permissions:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Permission denied")
        return context

    return check
