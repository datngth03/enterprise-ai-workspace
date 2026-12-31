"""Create two demo companies. Run from backend: python -m scripts.seed"""

from dataclasses import dataclass

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.database import build_engine
from app.core.security import AccessLevel, hash_password
from app.modules.identity.models import Role, User, UserRole
from app.modules.organization.models import Department, Organization


class SeedSettings(Settings):
    seed_password: SecretStr


@dataclass(frozen=True)
class DemoUser:
    email: str
    full_name: str
    department: str
    clearance: AccessLevel
    role: Role


@dataclass(frozen=True)
class DemoCompany:
    name: str
    slug: str
    departments: tuple[str, ...]
    users: tuple[DemoUser, ...]


HR, SALES, OPERATIONS = "Nhân sự", "Kinh doanh", "Vận hành"

COMPANIES = (
    DemoCompany(
        name="Minh An",
        slug="minh-an",
        departments=(HR, SALES, OPERATIONS),
        users=(
            DemoUser(
                "lan@minh-an.example", "Lan", HR, AccessLevel.CONFIDENTIAL, Role.KNOWLEDGE_MANAGER
            ),
            DemoUser("nam@minh-an.example", "Nam", SALES, AccessLevel.INTERNAL, Role.EMPLOYEE),
            DemoUser(
                "admin@minh-an.example", "Admin", OPERATIONS, AccessLevel.INTERNAL, Role.ORG_ADMIN
            ),
        ),
    ),
    DemoCompany(
        name="Hải Phong",
        slug="hai-phong",
        departments=(HR,),
        users=(
            DemoUser(
                "vy@hai-phong.example", "Vy", HR, AccessLevel.CONFIDENTIAL, Role.KNOWLEDGE_MANAGER
            ),
        ),
    ),
)


def seed(session: Session, password: str) -> list[str]:
    """Add the companies that do not exist yet and return their slugs."""
    existing = set(session.scalars(select(Organization.slug)))
    missing = [company for company in COMPANIES if company.slug not in existing]
    for company in missing:
        _add_company(session, company, password)
    return [company.slug for company in missing]


def _add_company(session: Session, company: DemoCompany, password: str) -> None:
    organization = Organization(name=company.name, slug=company.slug)
    session.add(organization)
    session.flush()  # sends the INSERT, which assigns organization.id

    departments = {
        name: Department(organization_id=organization.id, name=name) for name in company.departments
    }
    session.add_all(departments.values())
    session.flush()

    for user in company.users:
        session.add(
            User(
                organization_id=organization.id,
                department_id=departments[user.department].id,
                email=user.email,
                full_name=user.full_name,
                password_hash=hash_password(password),
                clearance=user.clearance,
                roles=[UserRole(role=user.role)],
            )
        )
    session.flush()


def main() -> None:
    settings = SeedSettings()
    engine = build_engine(settings.database_url.get_secret_value())
    # begin() commits when the block succeeds and rolls everything back when it fails.
    with Session(engine) as session, session.begin():
        added = seed(session, settings.seed_password.get_secret_value())
    engine.dispose()
    print(f"Added: {', '.join(added) or 'nothing, the demo companies already exist'}")


if __name__ == "__main__":
    main()
