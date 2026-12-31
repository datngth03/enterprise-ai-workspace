from app.core.auth import Permission
from app.modules.identity.models import Role

_READER = frozenset({Permission.DOCUMENT_READ, Permission.KNOWLEDGE_ASK})

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.EMPLOYEE: _READER,
    Role.KNOWLEDGE_MANAGER: _READER | {Permission.DOCUMENT_UPLOAD, Permission.DOCUMENT_MANAGE},
    Role.ORG_ADMIN: _READER
    | {Permission.USER_MANAGE, Permission.AUDIT_READ, Permission.USAGE_READ},
}
