import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.helpers import ADMIN, LAN, NAM, VY, auth, get_user, login

pytestmark = pytest.mark.usefixtures("demo_companies")

URL = "/api/v1/audit-events"


def test_login_events_carry_outcome_and_request_id(client: TestClient, session: Session) -> None:
    wrong = [login(client, LAN, "wrong") for _ in range(5)]
    blocked = login(client, LAN)
    right = login(client, NAM)
    assert (blocked.status_code, right.status_code) == (429, 200)

    events = client.get(URL, headers=auth(client, ADMIN)).json()["items"]

    # The newest event is the admin's own login.
    seen = [(event["outcome"], event["request_id"]) for event in events[1:]]
    assert seen == [
        ("success", right.headers["X-Request-ID"]),
        ("denied", blocked.headers["X-Request-ID"]),
        *(("failure", response.headers["X-Request-ID"]) for response in reversed(wrong)),
    ]
    assert {event["resource_id"] for event in events[2:]} == {str(get_user(session, LAN).id)}


def test_denied_permission_is_audited(client: TestClient, session: Session) -> None:
    refused = client.get(URL, headers=auth(client, NAM))
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "permission_denied"

    events = client.get(f"{URL}?action=audit.read", headers=auth(client, ADMIN)).json()

    assert events["total"] == 1
    (event,) = events["items"]
    assert event["outcome"] == "denied"
    assert event["actor_user_id"] == str(get_user(session, NAM).id)
    assert event["request_id"] == refused.headers["X-Request-ID"]


def test_admin_sees_only_their_own_company(client: TestClient) -> None:
    login(client, VY)
    login(client, "nobody@nowhere.example")
    login(client, NAM)

    events = client.get(URL, headers=auth(client, ADMIN)).json()

    assert [event["detail"]["email"] for event in events["items"]] == [ADMIN, NAM]
    assert events["total"] == 2


def test_filters_and_paging(client: TestClient, session: Session) -> None:
    for email in (LAN, NAM, LAN):
        login(client, email)
    headers = auth(client, ADMIN)
    session.execute(
        text(
            "UPDATE audit_event SET created_at = '2026-01-10T00:00:00Z'"
            " WHERE id = (SELECT min(id) FROM audit_event)"
        )
    )
    session.commit()

    def total(**filters: str) -> int:
        response = client.get(URL, headers=headers, params=filters)
        assert response.status_code == 200, response.text
        return response.json()["total"]

    lan = str(get_user(session, LAN).id)
    assert total() == 4
    assert total(actor_user_id=lan) == 2
    assert total(actor_user_id=lan, since="2026-01-10T00:00:01Z") == 1
    assert total(until="2026-01-10T00:00:00Z") == 0
    assert total(since="2026-01-10T07:00:00+07:00", until="2026-01-10T00:00:01Z") == 1
    assert total(action="document.upload") == 0

    page = client.get(f"{URL}?limit=1&offset=1", headers=headers).json()
    assert (len(page["items"]), page["total"]) == (1, 4)
    assert page["items"][0]["detail"]["email"] == LAN


@pytest.mark.parametrize(
    "query", ["action=%00", "since=2026-01-10T00:00:00", "offset=99999999999999999999", "limit=101"]
)
def test_bad_filters_are_rejected(client: TestClient, query: str) -> None:
    assert client.get(f"{URL}?{query}", headers=auth(client, ADMIN)).status_code == 422
