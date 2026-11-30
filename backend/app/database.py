from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

database_url = make_url(settings.DATABASE_URL.replace("postgres://", "postgresql://", 1))
if database_url.get_backend_name() == "postgresql":
    database_url = database_url.difference_update_query(["supa"])
engine = create_engine(
    database_url,
    connect_args={"check_same_thread": False}
    if database_url.get_backend_name() == "sqlite"
    else {},
)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
