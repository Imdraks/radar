"""
Database session configuration
"""
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import sessionmaker, Session, with_loader_criteria
from sqlalchemy.pool import QueuePool
from typing import Generator

from app.core.config import settings

def _set_postgres_statement_timeout(dbapi_connection, _connection_record):
    # Apply the session limit outside a transaction so rollback does not undo it.
    autocommit = dbapi_connection.autocommit
    dbapi_connection.autocommit = True
    try:
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET SESSION statement_timeout = 30000")
    finally:
        dbapi_connection.autocommit = autocommit


def create_database_engine(database_url: str | URL) -> Engine:
    engine = create_engine(
        database_url,
        poolclass=QueuePool,
        pool_pre_ping=True,
        pool_size=20,
        max_overflow=30,
        pool_timeout=30,
        pool_recycle=1800,
        echo=False,
    )
    if engine.dialect.name == "postgresql":
        event.listen(engine, "connect", _set_postgres_statement_timeout)
    return engine


engine = create_database_engine(settings.database_url)


# Session factory with optimizations
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,  # Don't expire objects after commit (reduces queries)
)


def get_db() -> Generator:
    """Dependency to get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@event.listens_for(Session, "do_orm_execute")
def exclude_deleted_workspaces(state):
    """Hide logically removed workspaces in web requests and background jobs alike."""
    if state.is_select or state.is_update or state.is_delete:
        from app.db.models.workspace import Workspace
        state.statement = state.statement.options(with_loader_criteria(Workspace, Workspace.deleted_at.is_(None), include_aliases=True))
