import uuid
from datetime import UTC, datetime, timedelta
from enum import IntEnum

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

ACCESS_TOKEN_LIFETIME = timedelta(minutes=60)
_JWT_ALGORITHM = "HS256"

# The library defaults are Argon2id with the RFC 9106 low-memory settings.
_password_hasher = PasswordHasher()


class AccessLevel(IntEnum):
    """Used for a user's clearance and a document's classification, so they compare with <=."""

    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def create_access_token(user_id: uuid.UUID, secret: str) -> str:
    now = datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + ACCESS_TOKEN_LIFETIME,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, secret, algorithm=_JWT_ALGORITHM)


def read_access_token(token: str, secret: str) -> uuid.UUID | None:
    """Return the user ID, or None when the token is forged, expired or malformed."""
    try:
        claims = jwt.decode(
            token,
            secret,
            # Fixed here: trusting the token's own "alg" header would accept unsigned tokens.
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "iat", "exp"]},
        )
        return uuid.UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None
