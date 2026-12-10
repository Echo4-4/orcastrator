"""host id -> live runtime. The only place that knows which backend a host uses."""
from __future__ import annotations

import threading

from ..db.models import Host
from .base import Runtime
from .docker.client import Connection
from .docker.runtime import DockerRuntime

_lock = threading.Lock()
_cache: dict[int, tuple[tuple, Runtime]] = {}


def _conn(h: Host) -> Connection:
    return Connection(kind=h.kind, url=h.url, tls_dir=h.tls_dir, tls_verify=h.tls_verify)


def get_runtime(host: Host) -> DockerRuntime:
    conn = _conn(host)
    with _lock:
        cached = _cache.get(host.id)
        if cached and cached[0] == (conn,):
            return cached[1]  # type: ignore[return-value]
        if cached:
            cached[1].close()
        rt = DockerRuntime(conn)
        _cache[host.id] = ((conn,), rt)
        return rt


def transient_runtime(h: Host) -> DockerRuntime:
    """For 'test connection' on an unsaved host."""
    return DockerRuntime(_conn(h))


def invalidate(host_id: int) -> None:
    with _lock:
        cached = _cache.pop(host_id, None)
    if cached:
        cached[1].close()
