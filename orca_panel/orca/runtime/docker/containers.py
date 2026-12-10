from __future__ import annotations

import shlex
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

import docker

from ..base import ContainerService
from .util import norm_progress, uptime_seconds

ACTIONS = {"start", "stop", "restart", "pause", "unpause", "kill", "remove"}


class DockerContainers(ContainerService):
    def __init__(self, rt):
        self.rt = rt

    @property
    def c(self) -> docker.DockerClient:
        return self.rt.client

    # ---------------------------------------------------------------- list
    def list(self, all: bool = True) -> list[dict]:
        raw = self.c.api.containers(all=all)
        running = [r["Id"] for r in raw if r.get("State") == "running"]
        started: dict[str, str] = {}

        def started_at(cid: str):
            try:
                return cid, self.c.api.inspect_container(cid)["State"].get("StartedAt")
            except docker.errors.DockerException:
                return cid, None

        if running:
            with ThreadPoolExecutor(max_workers=8) as pool:
                started = dict(pool.map(started_at, running))
        out = []
        for r in raw:
            labels = r.get("Labels") or {}
            ports, seen = [], set()
            for p in r.get("Ports") or []:
                key = (p.get("IP"), p.get("PrivatePort"), p.get("PublicPort"), p.get("Type"))
                if key not in seen:
                    seen.add(key)
                    ports.append({"ip": p.get("IP"), "private": p.get("PrivatePort"),
                                  "public": p.get("PublicPort"), "type": p.get("Type")})
            out.append({
                "id": r["Id"], "short_id": r["Id"][:12],
                "name": (r.get("Names") or ["/?"])[0].lstrip("/"),
                "image": r.get("Image"), "image_id": r.get("ImageID"),
                "command": r.get("Command"), "created": r.get("Created"),
                "state": r.get("State"), "status": r.get("Status"),
                "uptime": uptime_seconds(started.get(r["Id"])) if r.get("State") == "running" else None,
                "ports": ports,
                "networks": list(((r.get("NetworkSettings") or {}).get("Networks") or {}).keys()),
                "mounts": [{"type": m.get("Type"), "source": m.get("Name") or m.get("Source"),
                            "target": m.get("Destination")} for m in r.get("Mounts") or []],
                "stack": labels.get("com.docker.compose.project"),
                "service": labels.get("com.docker.compose.service"),
            })
        return sorted(out, key=lambda x: x["name"])

    def inspect(self, ref: str) -> dict:
        return self.c.api.inspect_container(ref)

    # ----------------------------------------------------------------- run
    @staticmethod
    def _kwargs(spec: dict) -> dict:
        kw: dict = {"image": spec["image"], "detach": True}
        if spec.get("name"):
            kw["name"] = spec["name"]
        cmd = spec.get("command")
        if cmd:
            kw["command"] = shlex.split(cmd) if isinstance(cmd, str) else cmd
        env = spec.get("env") or {}
        if env:
            kw["environment"] = [f"{k}={v}" for k, v in env.items()]
        ports = {}
        for p in spec.get("ports") or []:
            key = f"{p['container']}/{p.get('protocol', 'tcp')}" if "/" not in str(p["container"]) else str(p["container"])
            host = p.get("host")
            if host in (None, ""):
                ports[key] = None
            else:
                ports[key] = (p["ip"], int(host)) if p.get("ip") else int(host)
        if ports:
            kw["ports"] = ports
        binds = []
        for v in spec.get("volumes") or []:
            mode = v.get("mode") or "rw"
            binds.append(f"{v['source']}:{v['target']}:{mode}")
        if binds:
            kw["volumes"] = binds
        rp = spec.get("restart_policy") or {}
        if rp.get("name") and rp["name"] != "no":
            kw["restart_policy"] = {"Name": rp["name"], "MaximumRetryCount": int(rp.get("max_retries") or 0)}
        nets = spec.get("networks") or []
        if nets:
            kw["network_mode"] = nets[0]
        for k in ("hostname", "user", "working_dir", "labels", "tty", "stdin_open"):
            if spec.get(k):
                kw[k] = spec[k]
        return kw

    def run(self, spec: dict, job) -> dict:
        image = spec["image"]
        job.emit({"type": "step", "step": "image", "message": f"Checking image {image}"})
        try:
            self.c.images.get(image)
        except docker.errors.ImageNotFound:
            repo, tag = docker.utils.parse_repository_tag(image)
            job.emit({"type": "step", "step": "pull", "message": f"Pulling {image}"})
            for ev in self.c.api.pull(repo, tag=tag or "latest", stream=True, decode=True):
                job.emit(norm_progress(ev))
        job.emit({"type": "step", "step": "create", "message": "Creating container"})
        ct = self.c.containers.create(**self._kwargs(spec))
        for extra in (spec.get("networks") or [])[1:]:
            self.c.networks.get(extra).connect(ct.id)
        if spec.get("start", True):
            job.emit({"type": "step", "step": "start", "message": "Starting container"})
            ct.start()
        ct.reload()
        return {"id": ct.id, "name": ct.name, "status": ct.status}

    # ------------------------------------------------------------- actions
    def action(self, ids: list[str], action: str, force: bool = False, volumes: bool = False) -> list[dict]:
        if action not in ACTIONS:
            raise ValueError(f"Unknown action '{action}'")

        def one(cid: str) -> dict:
            try:
                ct = self.c.containers.get(cid)
                if action == "remove":
                    ct.remove(force=force, v=volumes)
                else:
                    getattr(ct, action)()
                return {"id": cid, "ok": True}
            except docker.errors.DockerException as e:
                return {"id": cid, "ok": False, "error": getattr(e, "explanation", None) or str(e)}

        with ThreadPoolExecutor(max_workers=8) as pool:
            return list(pool.map(one, ids))

    def rename(self, ref: str, name: str) -> None:
        self.c.containers.get(ref).rename(name)

    def commit(self, ref, repository, tag, message, author, pause) -> dict:
        img = self.c.containers.get(ref).commit(repository=repository, tag=tag or "latest",
                                                message=message or None, author=author or None, pause=pause)
        return {"id": img.id, "tags": img.tags}

    def prune(self) -> dict:
        r = self.c.containers.prune()
        return {"deleted": r.get("ContainersDeleted") or [], "space_reclaimed": r.get("SpaceReclaimed", 0)}

    # --------------------------------------------------------------- files
    def get_archive(self, ref: str, path: str) -> Iterator[bytes]:
        stream, _stat = self.c.api.get_archive(ref, path)
        yield from stream

    def put_archive(self, ref: str, path: str, data: bytes) -> None:
        if not self.c.api.put_archive(ref, path, data):
            raise ValueError("Docker refused the upload (does the destination directory exist?)")
