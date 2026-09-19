import os
import logging
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from sqlalchemy.pool import StaticPool

logger = logging.getLogger(__name__)

# Supabase PostgreSQL Database URL
# You can pass SUPABASE_DB_URL or DATABASE_URL environment variable
DATABASE_URL = os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL")

if not DATABASE_URL:
    logger.warning(
        "Neither SUPABASE_DB_URL nor DATABASE_URL environment variable is set. "
        "Falling back to in-memory SQLite database. "
        "For persistent storage, set DATABASE_URL or SUPABASE_DB_URL in environment variables."
    )
    DATABASE_URL = "sqlite:///:memory:"

# Convert legacy 'postgres://' scheme to SQLAlchemy compatible 'postgresql://'
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# SQLAlchemy engine optimized for PostgreSQL connection pooling and SQLite compatibility
_is_sqlite = DATABASE_URL.startswith("sqlite")
if _is_sqlite:
    _engine_kwargs = {
        "connect_args": {"check_same_thread": False},
    }
    if ":memory:" in DATABASE_URL:
        _engine_kwargs["poolclass"] = StaticPool
else:
    _engine_kwargs = {
        "pool_pre_ping": True,
        "pool_size": 10,
        "max_overflow": 20,
        "pool_recycle": 300,
        "connect_args": {"connect_timeout": 10},
    }

engine = create_engine(DATABASE_URL, **_engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Modern SQLAlchemy 2.0 declarative base."""
    pass


def verify_db_connection() -> bool:
    """Verify database connectivity at startup. Returns True if healthy."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Database connection verified successfully.")
        return True
    except Exception as e:
        logger.error(f"Database connection failed: {e}")
        return False


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
