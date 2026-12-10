from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class PortMap(BaseModel):
    container: str                     # "80" or "80/tcp"
    host: Optional[str] = None         # blank = random host port
    protocol: str = "tcp"
    ip: Optional[str] = None


class VolumeMount(BaseModel):
    source: str                        # named volume or host path
    target: str
    mode: Literal["rw", "ro"] = "rw"


class RestartPolicy(BaseModel):
    name: Literal["no", "always", "unless-stopped", "on-failure"] = "no"
    max_retries: int = 0


class RunSpec(BaseModel):
    image: str
    name: Optional[str] = None
    command: Optional[str] = None
    ports: list[PortMap] = []
    env: dict[str, str] = {}
    volumes: list[VolumeMount] = []
    networks: list[str] = []
    restart_policy: RestartPolicy = RestartPolicy()
    hostname: Optional[str] = None
    user: Optional[str] = None
    working_dir: Optional[str] = None
    labels: dict[str, str] = {}
    tty: bool = False
    stdin_open: bool = False
    start: bool = True


class ActionReq(BaseModel):
    ids: list[str] = Field(min_length=1)
    action: Literal["start", "stop", "restart", "pause", "unpause", "kill", "remove"]
    force: bool = False
    volumes: bool = False


class RenameReq(BaseModel):
    name: str = Field(min_length=1)


class CommitReq(BaseModel):
    repository: str = Field(min_length=1)
    tag: str = "latest"
    message: str = ""
    author: str = ""
    pause: bool = True


class Auth(BaseModel):
    username: str
    password: str
    registry: Optional[str] = None

    def as_config(self) -> dict:
        d = {"username": self.username, "password": self.password}
        if self.registry:
            d["serveraddress"] = self.registry
        return d


class PullReq(BaseModel):
    image: str = Field(min_length=1)   # repo[:tag]
    auth: Optional[Auth] = None


class PushReq(BaseModel):
    image: str = Field(min_length=1)
    auth: Optional[Auth] = None


class TagReq(BaseModel):
    repository: str = Field(min_length=1)
    tag: str = "latest"


class RemoveReq(BaseModel):
    ids: list[str] = Field(min_length=1)
    force: bool = False


class PruneImagesReq(BaseModel):
    all_unused: bool = False


class VolumeCreate(BaseModel):
    name: Optional[str] = None
    driver: str = "local"
    labels: dict[str, str] = {}
    driver_opts: dict[str, str] = {}


class NetworkCreate(BaseModel):
    name: str = Field(min_length=1)
    driver: str = "bridge"
    subnet: Optional[str] = None
    gateway: Optional[str] = None
    internal: bool = False
    attachable: bool = False
    labels: dict[str, str] = {}


class NetworkConnect(BaseModel):
    container: str
    aliases: list[str] = []
    ipv4: Optional[str] = None


class NetworkDisconnect(BaseModel):
    container: str
    force: bool = False


class SystemPruneReq(BaseModel):
    containers: bool = True
    images: bool = True
    networks: bool = True
    volumes: bool = False
    all_images: bool = False
    confirm: Literal["prune"]          # the UI makes the user type this


class StackValidate(BaseModel):
    compose_yaml: str


class StackDeploy(BaseModel):
    name: str
    compose_yaml: str
    env: dict[str, str] = {}


class StackAction(BaseModel):
    action: Literal["up", "start", "stop", "restart", "down"]
    volumes: bool = False


class HostIn(BaseModel):
    name: str = Field(min_length=1)
    kind: Literal["local", "tcp", "ssh"] = "local"
    url: str = ""
    tls_dir: str = ""
    tls_verify: bool = True
    is_default: bool = False
