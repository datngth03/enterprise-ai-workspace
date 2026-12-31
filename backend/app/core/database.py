import logging

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)


def build_engine(database_url: str) -> Engine:
    # pool_pre_ping replaces connections that died while idle, e.g. after a database restart.
    return create_engine(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 3})


def is_database_ready(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database is not reachable")
        return False
    return True
