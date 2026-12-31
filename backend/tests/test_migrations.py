from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from tests.conftest import alembic_config

TABLES = {
    "organization",
    "department",
    "app_user",
    "user_role",
    "audit_event",
    "document",
    "document_version",
    "document_chunk",
    "ai_request",
}


def test_migrations_go_up_down_and_up_again(postgres_url: str) -> None:
    # A database of its own, so dropping tables does not disturb the other tests.
    admin = create_engine(postgres_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text("CREATE DATABASE migration_test"))
    admin.dispose()
    url = make_url(postgres_url).set(database="migration_test")
    config = alembic_config(url.render_as_string(hide_password=False))
    engine = create_engine(url)

    command.upgrade(config, "head")
    assert TABLES <= set(inspect(engine).get_table_names())

    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]

    command.upgrade(config, "head")
    command.check(config)  # fails when the models and the migrations disagree
    engine.dispose()
