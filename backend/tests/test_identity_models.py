from collections.abc import Callable

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import AccessLevel
from app.modules.identity.models import Role, User, UserRole
from app.modules.organization.models import Department, Organization

AddDepartment = Callable[[str], Department]


@pytest.fixture
def add_department(session: Session) -> AddDepartment:
    """Create a company with one department called HR."""

    def add(slug: str) -> Department:
        organization = Organization(name=slug, slug=slug)
        session.add(organization)
        session.flush()
        department = Department(organization_id=organization.id, name="HR")
        session.add(department)
        session.flush()
        return department

    return add


def make_user(department: Department, **overrides: object) -> User:
    values = {
        "organization_id": department.organization_id,
        "department_id": department.id,
        "email": "lan@a.example",
        "full_name": "Lan",
        "password_hash": "not-a-real-hash",
        "clearance": AccessLevel.INTERNAL,
    }
    return User(**(values | overrides))


def assert_rejected(session: Session, row: object, constraint: str) -> None:
    session.add(row)
    with pytest.raises(IntegrityError) as error:
        session.flush()
    assert error.value.orig.diag.constraint_name == constraint


def test_user_can_join_a_department_of_their_own_company(
    session: Session, add_department: AddDepartment
) -> None:
    user = make_user(add_department("a"), roles=[UserRole(role=role) for role in Role])
    session.add(user)
    session.flush()
    session.expire_all()

    assert user.is_active is True
    assert user.clearance == AccessLevel.INTERNAL
    assert {row.role for row in user.roles} == set(Role)


def test_user_cannot_join_a_department_of_another_company(
    session: Session, add_department: AddDepartment
) -> None:
    ours, theirs = add_department("a"), add_department("b")

    user = make_user(ours, department_id=theirs.id)

    assert_rejected(session, user, "fk_app_user_organization_id_department_id")


def test_role_cannot_belong_to_another_company_than_its_user(
    session: Session, add_department: AddDepartment
) -> None:
    ours, theirs = add_department("a"), add_department("b")
    user = make_user(ours)
    session.add(user)
    session.flush()

    role = UserRole(organization_id=theirs.organization_id, user_id=user.id, role=Role.EMPLOYEE)

    assert_rejected(session, role, "fk_user_role_organization_id_user_id")


def test_email_is_unique_whatever_the_case(session: Session, add_department: AddDepartment) -> None:
    session.add(make_user(add_department("a")))
    session.flush()

    duplicate = make_user(add_department("b"), email="LAN@a.example")

    assert_rejected(session, duplicate, "uq_app_user_email_lower")


@pytest.mark.parametrize("clearance", [-1, 4])
def test_clearance_must_be_a_known_level(
    session: Session, add_department: AddDepartment, clearance: int
) -> None:
    user = make_user(add_department("a"), clearance=clearance)

    assert_rejected(session, user, "ck_app_user_clearance")


def test_role_must_be_known(session: Session, add_department: AddDepartment) -> None:
    user = make_user(add_department("a"), roles=[UserRole(role="superuser")])

    assert_rejected(session, user, "ck_user_role_role")


def test_department_name_is_unique_inside_one_company_only(
    session: Session, add_department: AddDepartment
) -> None:
    ours = add_department("a")
    add_department("b")  # also has a department called HR

    duplicate = Department(organization_id=ours.organization_id, name="HR")

    assert_rejected(session, duplicate, "uq_department_organization_id_name")
