import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, declarative_base

load_dotenv()

# Postgres when DATABASE_URL is set, otherwise a local file.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip() or "sqlite:///./grocery.db"
IS_POSTGRES = DATABASE_URL.startswith("postgres")

if IS_POSTGRES:
    # pre_ping: the hosted database sleeps when idle and drops old connections.
    engine = create_engine("postgresql+psycopg://" + DATABASE_URL.split("://", 1)[1], pool_pre_ping=True)
else:
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


@event.listens_for(Base.metadata, "before_create")
def _enable_vectors(_target, connection, **_):
    if IS_POSTGRES:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def ensure_schema():
    """Add columns introduced after a database was first created.

    SQLAlchemy's create_all() only creates missing tables, never missing
    columns, so an existing grocery.db needs this to gain owner_token.
    Legacy rows keep owner_token = NULL and are therefore unreadable by any
    caller, which is the safe outcome for chats created before scoping existed.
    """
    from sqlalchemy import inspect

    inspector = inspect(engine)
    if "chat_sessions" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("chat_sessions")}
    if "owner_token" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE chat_sessions ADD COLUMN owner_token VARCHAR"))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_chat_sessions_owner_token "
                "ON chat_sessions (owner_token)"
            ))
