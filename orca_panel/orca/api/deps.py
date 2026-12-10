from __future__ import annotations

from anyio import to_thread
from fastapi import Depends, HTTPException
from sqlmodel import Session

from ..db.models import Host
from ..db.session import get_session
from ..runtime.docker.runtime import DockerRuntime
from ..runtime.registry import get_runtime


async def call(fn, *args, **kwargs):
    """Run a blocking service call off the event loop."""
    return await to_thread.run_sync(lambda: fn(*args, **kwargs))


def host_runtime(host_id: int, session: Session = Depends(get_session)) -> DockerRuntime:
    host = session.get(Host, host_id)
    if not host:
        raise HTTPException(404, f"Unknown host {host_id}")
    return get_runtime(host)
