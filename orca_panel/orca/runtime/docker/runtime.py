from __future__ import annotations

import docker

from ..base import Runtime
from .client import Connection
from .compose import DockerStacks
from .containers import DockerContainers
from .images import DockerImages
from .networks import DockerNetworks
from .stats import StatsSampler
from .system import DockerSystem
from .volumes import DockerVolumes


class DockerRuntime(Runtime):
    def __init__(self, conn: Connection):
        self.conn = conn
        self._client: docker.DockerClient | None = None
        self.containers = DockerContainers(self)
        self.images = DockerImages(self)
        self.volumes = DockerVolumes(self)
        self.networks = DockerNetworks(self)
        self.system = DockerSystem(self)
        self.stacks = DockerStacks(self)
        self.stats = StatsSampler(self)

    @property
    def client(self) -> docker.DockerClient:
        """Shared client for short request/response calls."""
        if self._client is None:
            self._client = self.conn.new_client(timeout=60)
        return self._client

    def stream_client(self) -> docker.DockerClient:
        """Dedicated client for one long-lived stream (logs, events, exec).
        Closing it breaks the socket, which is how a stream gets cancelled."""
        return self.conn.new_client(timeout=None)

    def ping(self) -> dict:
        v = self.client.version()
        return {"ok": True, "version": v.get("Version"), "api_version": v.get("ApiVersion"),
                "os": v.get("Os"), "arch": v.get("Arch")}

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None
