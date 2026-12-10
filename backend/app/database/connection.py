"""
Database engine factory.

Lazily opens connections — do NOT try to open a real connection at import time
on serverless platforms (Vercel, Lambda). The eager connect+sys.exit pattern
used to make local dev crash fast, but on Vercel it turns every cold-start
transient into a FUNCTION_INVOCATION_FAILED. Let SQLAlchemy connect on the
first query and let FastAPI serve a 500 with a proper traceback if it can't.
"""
import logging

from sqlmodel import SQLModel, create_engine, Session

from app.config.settings import settings

logger = logging.getLogger("Database")

# PostgreSQL in prod. `pool_pre_ping` catches stale pooled conns, `pool_recycle`
# rolls connections every 5 minutes to stay under Supabase's pooler timeouts.
engine = create_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=300,
)


def init_db() -> None:
    """Register models with SQLModel.metadata. Schema is managed by Alembic."""
    import app.models  # noqa: F401 -- side effect: register tables
    logger.info("[Database] Models registered; schema is managed by Alembic migrations.")


def get_session():
    with Session(engine) as session:
        yield session
