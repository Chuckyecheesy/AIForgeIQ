from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def make_engine(database_path):
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{path}")


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
