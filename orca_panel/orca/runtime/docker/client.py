"""Host connection factory: local socket, TCP(+TLS) or SSH."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import docker


@dataclass(frozen=True)
class Connection:
    kind: str = "local"
    url: str = ""
    tls_dir: str = ""
    tls_verify: bool = True

    @property
    def base_url(self) -> str:
        if self.kind == "local":
            if os.environ.get("DOCKER_HOST"):
                return os.environ["DOCKER_HOST"]
            return "npipe:////./pipe/docker_engine" if sys.platform == "win32" else "unix:///var/run/docker.sock"
        url = self.url.strip()
        if self.kind == "tcp" and not url.startswith(("tcp://", "http://", "https://")):
            url = "tcp://" + url
        if self.kind == "ssh" and not url.startswith("ssh://"):
            url = "ssh://" + url
        return url

    def tls_config(self):
        if self.kind != "tcp" or not self.tls_dir:
            return None
        d = Path(self.tls_dir).expanduser()
        ca, cert, key = d / "ca.pem", d / "cert.pem", d / "key.pem"
        return docker.tls.TLSConfig(
            client_cert=(str(cert), str(key)) if cert.exists() and key.exists() else None,
            ca_cert=str(ca) if ca.exists() else None,
            verify=self.tls_verify,
        )

    def new_client(self, timeout: float | None = 30) -> docker.DockerClient:
        return docker.DockerClient(
            base_url=self.base_url,
            tls=self.tls_config() or False,
            timeout=timeout,
            use_ssh_client=self.kind == "ssh",
        )

    def env(self) -> dict:
        """Environment for the `docker compose` CLI."""
        env = {"DOCKER_HOST": self.base_url}
        if self.kind == "tcp" and self.tls_dir:
            env["DOCKER_TLS_VERIFY"] = "1" if self.tls_verify else ""
            env["DOCKER_CERT_PATH"] = str(Path(self.tls_dir).expanduser())
        return env
