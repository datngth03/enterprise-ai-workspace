import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine

from app.core.config import Settings
from app.main import create_app

# Nothing listens on port 1, so connecting fails at once.
UNREACHABLE_DATABASE = "postgresql+psycopg://eaw:not-a-real-password@127.0.0.1:1/eaw"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(Settings(database_url=UNREACHABLE_DATABASE)))


def test_live_does_not_need_the_database(client: TestClient) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_503_when_the_database_is_down(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "database_unavailable"}


def test_ready_returns_200_when_the_database_answers(client: TestClient) -> None:
    client.app.state.engine = create_engine("sqlite://")

    assert client.get("/health/ready").status_code == 200


def test_settings_require_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_do_not_print_the_password() -> None:
    settings = Settings(database_url=UNREACHABLE_DATABASE)

    assert "not-a-real-password" not in repr(settings)
