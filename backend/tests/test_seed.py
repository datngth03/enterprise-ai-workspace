from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import AccessLevel
from app.modules.identity.models import User
from app.modules.organization.models import Department, Organization
from scripts.seed import seed
from tests.helpers import PASSWORD


def test_seed_creates_the_users_of_the_test_plan(session: Session) -> None:
    assert seed(session, PASSWORD) == ["minh-an", "hai-phong"]

    rows = session.execute(
        select(User.full_name, Organization.name, Department.name, User.clearance)
        .join(Organization, Organization.id == User.organization_id)
        .join(Department, Department.id == User.department_id)
    )
    assert {tuple(row) for row in rows} == {
        ("Lan", "Minh An", "Nhân sự", AccessLevel.CONFIDENTIAL),
        ("Nam", "Minh An", "Kinh doanh", AccessLevel.INTERNAL),
        ("Admin", "Minh An", "Vận hành", AccessLevel.INTERNAL),
        ("Vy", "Hải Phong", "Nhân sự", AccessLevel.CONFIDENTIAL),
    }


def test_seed_stores_salted_argon2id_hashes(session: Session) -> None:
    seed(session, PASSWORD)

    hashes = list(session.scalars(select(User.password_hash)))
    assert len(set(hashes)) == 4
    for password_hash in hashes:
        assert password_hash.startswith("$argon2id$")
        assert PasswordHasher().verify(password_hash, PASSWORD)


def test_seed_twice_adds_nothing(session: Session) -> None:
    seed(session, PASSWORD)

    assert seed(session, PASSWORD) == []
    assert len(session.scalars(select(User)).all()) == 4
