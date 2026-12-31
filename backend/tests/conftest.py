from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

from app.core import security
from app.core.config import Settings
from app.core.database import get_session
from app.main import create_app
from scripts.seed import seed
from tests.helpers import JWT_SECRET, PASSWORD

POSTGRES_IMAGE = "pgvector/pgvector:1.0.0-pg17"  # same as docker-compose.yml
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def alembic_config(database_url: str) -> Config:
    config = Config(ALEMBIC_INI)
    config.attributes["database_url"] = database_url
    return config


@pytest.fixture(scope="session", autouse=True)
def fast_password_hashing() -> Iterator[None]:
    """Argon2 is slow on purpose. Tests only need it to be correct."""
    original = security._password_hasher
    security._password_hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    yield
    security._password_hasher = original


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """One throwaway PostgreSQL container for the whole test run."""
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def engine(postgres_url: str) -> Iterator[Engine]:
    command.upgrade(alembic_config(postgres_url), "head")
    engine = create_engine(postgres_url)
    yield engine
    engine.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    """Each test runs in a transaction that is rolled back, so tests cannot see each other."""
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def open_session(connection: Connection) -> Session:
    # A commit only releases a savepoint inside the test's transaction.
    return Session(connection, join_transaction_mode="create_savepoint")


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    with open_session(connection) as session:
        yield session


@pytest.fixture
def demo_companies(session: Session) -> None:
    """Lan, Nam and Admin at Minh An, Vy at Hai Phong. See TEST_PLAN.md."""
    seed(session, PASSWORD)
    session.commit()


@pytest.fixture
def client(connection: Connection, postgres_url: str, tmp_path: Path) -> TestClient:
    """The real app on the test's transaction."""
    app = create_app(
        Settings(
            _env_file=None,
            database_url=postgres_url,
            jwt_secret=JWT_SECRET,
            storage_dir=tmp_path / "storage",
        )
    )

    def session_per_request() -> Iterator[Session]:
        # Like production: whatever a request forgets to commit is lost.
        with open_session(connection) as session:
            yield session

    app.dependency_overrides[get_session] = session_per_request
    return TestClient(app)
