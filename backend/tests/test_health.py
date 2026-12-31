from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine

from app.core.config import Settings
from app.main import create_app
from tests.helpers import JWT_SECRET

# Nothing listens on port 1, so connecting fails at once.
UNREACHABLE_DATABASE = "postgresql+psycopg://eaw:not-a-real-password@127.0.0.1:1/eaw"


def make_settings(**overrides: object) -> Settings:
    values = {
        "database_url": UNREACHABLE_DATABASE,
        "jwt_secret": JWT_SECRET,
        "storage_dir": "unused",
    }
    return Settings(_env_file=None, **(values | overrides))


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(make_settings(storage_dir=tmp_path / "storage")))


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


def test_settings_have_no_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("STORAGE_DIR", raising=False)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    missing = {item["loc"][0] for item in error.value.errors()}
    assert missing == {"database_url", "jwt_secret", "storage_dir"}


def test_settings_do_not_print_the_password() -> None:
    assert "not-a-real-password" not in repr(make_settings())


def test_short_jwt_secret_is_refused_without_printing_it() -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(jwt_secret="too-short-secret")

    assert "too-short-secret" not in str(error.value)
