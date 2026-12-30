from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = "sqlite:///./grocery.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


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
    from sqlalchemy import inspect, text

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
