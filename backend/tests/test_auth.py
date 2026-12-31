import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.auth import AuthContext, Permission, require
from app.core.security import AccessLevel
from app.modules.auditing.models import AuditEvent
from app.modules.identity import service
from app.modules.identity.models import Role, User, UserRole
from app.modules.organization.models import Organization
from scripts.seed import seed
from tests.conftest import JWT_SECRET

PASSWORD = "only-used-in-tests"
LAN, NAM = "lan@minh-an.example", "nam@minh-an.example"
ADMIN, VY = "admin@minh-an.example", "vy@hai-phong.example"


@pytest.fixture(autouse=True)
def demo_companies(session: Session) -> None:
    seed(session, PASSWORD)


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def auth(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email).json()['access_token']}"}


def get_user(session: Session, email: str) -> User:
    return session.scalars(select(User).where(User.email == email)).one()


# --- Login


def test_login_then_me(client: TestClient) -> None:
    response = login(client, LAN)
    assert response.status_code == 200
    assert response.json()["expires_in"] == 3600

    me = client.get("/api/v1/me", headers=auth(client, LAN)).json()

    assert me["full_name"] == "Lan"
    assert me["organization"]["name"] == "Minh An"
    assert me["department"]["name"] == "Nhân sự"
    assert me["roles"] == ["knowledge_manager"]
    assert me["clearance"] == 2
    assert "password_hash" not in me


def test_email_case_does_not_matter(client: TestClient) -> None:
    assert login(client, LAN.upper()).status_code == 200


def test_every_refused_login_looks_the_same(client: TestClient, session: Session) -> None:
    get_user(session, NAM).is_active = False
    session.get_one(Organization, get_user(session, VY).organization_id).is_active = False
    session.flush()

    responses = [
        login(client, LAN, "wrong"),
        login(client, "nobody@nowhere.example"),
        login(client, NAM),  # locked user, right password
        login(client, VY),  # locked company, right password
    ]

    assert {response.status_code for response in responses} == {401}
    assert len({response.text for response in responses}) == 1


def test_unknown_email_costs_one_hash_too(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked = []
    monkeypatch.setattr(service, "verify_password", lambda *args: checked.append(args))

    login(client, "nobody@nowhere.example")

    assert len(checked) == 1


@pytest.mark.parametrize("email", ["no-at-sign", "a@b\u0000.example", "a b@c.example", "a@" * 200])
def test_malformed_email_is_rejected(client: TestClient, email: str) -> None:
    assert login(client, email).status_code == 422


# --- AC-01


@pytest.mark.parametrize("email", [LAN, "nobody@nowhere.example"])
def test_sixth_attempt_after_five_failures_gets_429(client: TestClient, email: str) -> None:
    for attempt in range(5):
        # Changing the case must not start a new count.
        address = email.upper() if attempt % 2 else email
        assert login(client, address, "wrong").status_code == 401

    assert login(client, email).status_code == 429
    assert login(client, NAM).status_code == 200


def test_login_works_again_after_15_minutes(client: TestClient, session: Session) -> None:
    for _ in range(5):
        login(client, LAN, "wrong")

    def make_failures_older(minutes: int) -> None:
        age = text("now() - make_interval(mins => :minutes)").bindparams(minutes=minutes)
        session.execute(update(AuditEvent).values(created_at=age))

    make_failures_older(14)
    assert login(client, LAN).status_code == 429
    make_failures_older(16)
    assert login(client, LAN).status_code == 200


def test_logins_are_audited_without_the_password(client: TestClient, session: Session) -> None:
    login(client, LAN, "wrong-password")
    login(client, LAN)
    login(client, "nobody@nowhere.example")

    failure, success, unknown = session.scalars(select(AuditEvent).order_by(AuditEvent.id))
    lan = get_user(session, LAN)

    assert (failure.outcome, failure.actor_user_id, failure.resource_id) == (
        "failure",
        None,
        lan.id,
    )
    assert (success.outcome, success.actor_user_id) == ("success", lan.id)
    assert failure.organization_id == success.organization_id == lan.organization_id
    assert (unknown.outcome, unknown.organization_id, unknown.resource_id) == (
        "failure",
        None,
        None,
    )
    assert [event.detail for event in (failure, success)] == [{"email": LAN}] * 2


# --- Rights are read on every request


def test_locking_a_user_works_on_the_next_request(client: TestClient, session: Session) -> None:
    headers = auth(client, LAN)
    assert client.get("/api/v1/me", headers=headers).status_code == 200

    get_user(session, LAN).is_active = False
    session.flush()

    assert client.get("/api/v1/me", headers=headers).status_code == 401


def test_locking_a_company_works_on_the_next_request(client: TestClient, session: Session) -> None:
    lan, vy = auth(client, LAN), auth(client, VY)

    session.get_one(Organization, get_user(session, LAN).organization_id).is_active = False
    session.flush()

    assert client.get("/api/v1/me", headers=lan).status_code == 401
    assert client.get("/api/v1/me", headers=vy).status_code == 200


def test_new_rights_apply_without_a_new_token(client: TestClient, session: Session) -> None:
    headers = auth(client, NAM)
    nam = get_user(session, NAM)

    nam.clearance = AccessLevel.PUBLIC
    nam.roles = [UserRole(role=Role.ORG_ADMIN)]
    session.flush()

    me = client.get("/api/v1/me", headers=headers).json()
    assert (me["clearance"], me["roles"]) == (0, ["org_admin"])


# --- Tokens


def test_token_carries_no_rights(client: TestClient) -> None:
    token = login(client, LAN).json()["access_token"]

    claims = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])

    assert claims.keys() == {"sub", "iat", "exp", "jti"}


def make_token(claims: dict, key: str = JWT_SECRET, algorithm: str = "HS256") -> str:
    now = datetime.now(UTC)
    values = {"iat": now, "exp": now + timedelta(minutes=5)} | claims
    return jwt.encode(
        {name: value for name, value in values.items() if value is not None}, key, algorithm
    )


def test_bad_tokens_are_refused(client: TestClient, session: Session) -> None:
    lan = str(get_user(session, LAN).id)
    past = datetime.now(UTC) - timedelta(seconds=1)
    tokens = {
        "garbage": "not-a-token",
        "expired": make_token({"sub": lan, "exp": past}),
        "never expires": make_token({"sub": lan, "exp": None}),
        "other secret": make_token({"sub": lan}, key="another-secret-of-at-least-32-characters"),
        "unsigned": make_token({"sub": lan}, key="", algorithm="none"),
        "other algorithm": make_token({"sub": lan}, key=JWT_SECRET * 2, algorithm="HS512"),
        "sub is not an ID": make_token({"sub": "lan"}),
        "unknown user": make_token({"sub": str(uuid.uuid4())}),
    }
    # The same helper makes a token that works, so the ones above fail for the reason they name.
    good = {"Authorization": f"Bearer {make_token({'sub': lan})}"}
    assert client.get("/api/v1/me", headers=good).status_code == 200

    for name, token in tokens.items():
        response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, name
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_every_endpoint_except_login_needs_a_token(client: TestClient) -> None:
    checked = 0
    for path, methods in client.app.openapi()["paths"].items():
        if path.startswith("/health/") or path == "/api/v1/auth/login":
            continue
        for method in methods:
            url = path.replace("{id}", str(uuid.uuid4()))
            assert client.request(method, url).status_code == 401, f"{method} {path}"
            checked += 1
    assert checked >= 2


# --- Permissions, copied by hand from REQUIREMENTS.md

READER = {"document.read", "knowledge.ask"}
EXPECTED_PERMISSIONS = {
    NAM: READER,
    LAN: READER | {"document.upload", "document.manage"},
    ADMIN: READER | {"user.manage", "audit.read", "usage.read"},
}


@pytest.mark.parametrize("email", EXPECTED_PERMISSIONS)
@pytest.mark.parametrize("permission", Permission)
def test_permission_matrix(client: TestClient, email: str, permission: Permission) -> None:
    @client.app.get("/needs-permission")
    def endpoint(context: Annotated[AuthContext, Depends(require(permission))]) -> str:
        return context.clearance.name

    response = client.get("/needs-permission", headers=auth(client, email))

    assert response.status_code == (200 if permission in EXPECTED_PERMISSIONS[email] else 403)


def test_several_roles_add_up(client: TestClient, session: Session) -> None:
    nam = get_user(session, NAM)
    nam.roles.append(UserRole(role=Role.ORG_ADMIN))
    session.flush()

    context = service.load_auth_context(session, nam.id)

    assert context.permissions == EXPECTED_PERMISSIONS[ADMIN]


# --- Tenant isolation


def test_departments_come_from_the_callers_company_only(client: TestClient) -> None:
    def departments(email: str, query: str = "") -> tuple[list[str], int]:
        page = client.get(f"/api/v1/departments{query}", headers=auth(client, email)).json()
        return [item["name"] for item in page["items"]], page["total"]

    names, total = departments(LAN)
    assert (set(names), total) == ({"Nhân sự", "Kinh doanh", "Vận hành"}, 3)
    assert departments(VY) == (["Nhân sự"], 1)
    assert departments(LAN, "?limit=1&offset=1") == (names[1:2], 3)
