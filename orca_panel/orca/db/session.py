from __future__ import annotations

from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine, select

from ..config import settings
from . import models

_engine = None


def engine():
    global _engine
    if _engine is None:
        settings.ensure_dirs()
        _engine = create_engine(settings.db_url, connect_args={"check_same_thread": False})
    return _engine


def reset_engine() -> None:
    global _engine
    _engine = None


def init_db() -> None:
    SQLModel.metadata.create_all(engine())
    with Session(engine()) as s:
        if not s.exec(select(models.Host)).first():
            s.add(models.Host(name="Local", kind="local", is_default=True))
            s.commit()


def get_session() -> Iterator[Session]:
    with Session(engine()) as s:
        yield s
