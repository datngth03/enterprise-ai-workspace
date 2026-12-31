import secrets
import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.auth import AuthContext
from app.core.security import AccessLevel, hash_password, verify_password
from app.modules.auditing import service as auditing
from app.modules.identity.models import Role, User
from app.modules.identity.permissions import ROLE_PERMISSIONS
from app.modules.organization import service as organizations

MAX_FAILED_LOGINS = 5
FAILED_LOGIN_WINDOW = timedelta(minutes=15)

_UNKNOWN_USER_HASH = hash_password(secrets.token_urlsafe())


class InvalidCredentialsError(Exception):
    """Unknown email, wrong password or locked account. Callers must not tell which."""


class TooManyLoginAttemptsError(Exception):
    pass


def login(session: Session, email: str, password: str) -> uuid.UUID:
    """Return the ID of the user these credentials belong to."""
    email = email.lower()
    if auditing.count_failed_logins(session, email, FAILED_LOGIN_WINDOW) >= MAX_FAILED_LOGINS:
        raise TooManyLoginAttemptsError

    user = session.scalar(select(User).where(func.lower(User.email) == email))
    # Hash something for an unknown email too, so the response time does not reveal real emails.
    password_matches = verify_password(user.password_hash if user else _UNKNOWN_USER_HASH, password)
    user_id = user.id if user else None
    succeeded = (
        user_id is not None and password_matches and load_auth_context(session, user_id) is not None
    )

    auditing.record_login(
        session,
        email=email,
        user_id=user_id,
        organization_id=user.organization_id if user else None,
        succeeded=succeeded,
    )
    session.commit()  # before raising, otherwise the failed attempt would be rolled back

    if user_id is None or not succeeded:
        raise InvalidCredentialsError
    return user_id


def load_auth_context(session: Session, user_id: uuid.UUID) -> AuthContext | None:
    """Read the user's current rights. None when the user or their company is locked."""
    user = session.scalar(
        select(User)
        .options(joinedload(User.roles))
        .where(
            User.id == user_id,
            User.is_active,
            User.organization_id.in_(organizations.active_organization_ids()),
        )
    )
    if user is None:
        return None
    return AuthContext(
        user_id=user.id,
        organization_id=user.organization_id,
        department_id=user.department_id,
        clearance=AccessLevel(user.clearance),
        permissions=frozenset().union(*(ROLE_PERMISSIONS[Role(row.role)] for row in user.roles)),
    )


def get_user(session: Session, context: AuthContext) -> User:
    return session.get_one(User, context.user_id)
