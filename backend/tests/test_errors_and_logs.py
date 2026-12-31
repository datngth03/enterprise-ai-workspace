import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.database import build_engine
from app.core.logging import configure_logging
from tests.helpers import LAN, PASSWORD, auth, login


def add_broken_endpoint(client: TestClient) -> None:
    @client.app.get("/broken")
    def broken() -> None:
        raise RuntimeError("internal detail")


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [
        ("GET", "/api/v1/me", 401, "not_authenticated"),
        ("GET", "/no-such-page", 404, "not_found"),
        ("DELETE", "/api/v1/me", 405, "method_not_allowed"),
        ("POST", "/api/v1/auth/login", 422, "validation_error"),
        ("GET", "/broken", 500, "internal_error"),
    ],
)
def test_errors_share_one_format(
    client: TestClient, method: str, path: str, status: int, code: str
) -> None:
    add_broken_endpoint(client)

    response = client.request(method, path)

    assert response.status_code == status
    assert response.json().keys() == {"error"}
    error = response.json()["error"]
    assert error.keys() == {"code", "message", "request_id"}
    assert error["code"] == code
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_500_hides_the_cause_and_the_log_has_it(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging()  # capsys replaced stdout after the app was created
    add_broken_endpoint(client)

    response = client.get("/broken")

    for hidden in ("internal detail", "RuntimeError", "Traceback", ".py"):
        assert hidden not in response.text
    entries = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    (entry,) = [entry for entry in entries if "exception" in entry]
    assert "RuntimeError: internal detail" in entry["exception"]
    assert entry["request_id"] == response.headers["X-Request-ID"]


def test_request_id_is_new_each_time_and_not_chosen_by_the_client(client: TestClient) -> None:
    mine = {"X-Request-ID": "chosen-by-client"}

    ids = {client.get("/health/live", headers=mine).headers["X-Request-ID"] for _ in range(3)}

    assert len(ids) == 3
    assert "chosen-by-client" not in ids


@pytest.mark.usefixtures("demo_companies")
def test_each_request_is_logged_once_without_private_data(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging()  # capsys replaced stdout after the app was created
    token = login(client, LAN).json()["access_token"]
    login(client, LAN, "a-wrong-password")
    client.get("/api/v1/departments?limit=7", headers={"Authorization": f"Bearer {token}"})

    lines = capsys.readouterr().out.splitlines()
    # httpx2 is the test client, not the API.
    output = "\n".join(line for line in lines if json.loads(line)["logger"] != "httpx2")

    finished = [
        entry
        for entry in map(json.loads, output.splitlines())
        if entry["message"] == "Request finished"
    ]
    assert [(entry["method"], entry["path"], entry["status"]) for entry in finished] == [
        ("POST", "/api/v1/auth/login", 200),
        ("POST", "/api/v1/auth/login", 401),
        ("GET", "/api/v1/departments", 200),
    ]
    assert all(entry["request_id"] and entry["duration_ms"] >= 0 for entry in finished)
    for private in (PASSWORD, "a-wrong-password", token, "limit=7"):
        assert private not in output


def test_validation_error_does_not_repeat_the_password(client: TestClient) -> None:
    password = "my-real-password" * 20  # too long

    response = login(client, LAN, password)

    assert response.status_code == 422
    assert "body.password" in response.json()["error"]["message"]
    assert "my-real-password" not in response.text


def test_sql_errors_do_not_contain_the_values(postgres_url: str) -> None:
    engine = build_engine(postgres_url)

    with engine.connect() as connection, pytest.raises(DBAPIError) as error:
        connection.execute(text("SELECT * FROM no_such_table WHERE x = :x"), {"x": "salary 5000"})

    engine.dispose()
    assert "no_such_table" in str(error.value)
    assert "salary 5000" not in str(error.value)


@pytest.mark.usefixtures("demo_companies")
def test_successful_responses_have_a_request_id_too(client: TestClient) -> None:
    assert client.get("/api/v1/me", headers=auth(client, LAN)).headers["X-Request-ID"]
