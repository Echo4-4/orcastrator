from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(timezone.utc)


class Host(SQLModel, table=True):
    """A saved Docker daemon connection. kind: local | tcp | ssh."""
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)
    kind: str = "local"
    url: str = ""                      # tcp://host:2376 or ssh://user@host ; empty for local
    tls_dir: str = ""                  # directory holding ca.pem / cert.pem / key.pem (tcp only)
    tls_verify: bool = True
    is_default: bool = False
    created_at: datetime = Field(default_factory=now)


class Preference(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str = "null"                # JSON-encoded


class Stack(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("host_id", "name"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    host_id: int = Field(foreign_key="host.id", index=True)
    name: str
    compose_yaml: str = ""
    env_json: str = "{}"
    created_at: datetime = Field(default_factory=now)
    updated_at: datetime = Field(default_factory=now)


class StackRevision(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    stack_id: int = Field(foreign_key="stack.id", index=True)
    compose_yaml: str = ""
    created_at: datetime = Field(default_factory=now)
