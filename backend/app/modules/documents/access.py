"""The one place that decides which documents a user may see. Every query must use it."""

from sqlalchemy import ColumnElement, and_, or_

from app.core.auth import AuthContext
from app.modules.documents.models import Document


def readable_documents(context: AuthContext) -> ColumnElement[bool]:
    return and_(
        Document.organization_id == context.organization_id,
        Document.deleted_at.is_(None),
        or_(Document.department_id.is_(None), Document.department_id == context.department_id),
        Document.classification <= context.clearance,
    )
