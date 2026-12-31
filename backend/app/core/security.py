from enum import IntEnum

from argon2 import PasswordHasher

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
