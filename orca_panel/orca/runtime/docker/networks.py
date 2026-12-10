from __future__ import annotations

import docker

from ..base import NetworkService

BUILTIN = {"bridge", "host", "none"}


class DockerNetworks(NetworkService):
    def __init__(self, rt):
        self.rt = rt

    @property
    def c(self):
        return self.rt.client

    def list(self) -> list[dict]:
        out = []
        for n in self.c.api.networks():
            # the list endpoint omits attached containers; inspect gives them
            try:
                full = self.c.api.inspect_network(n["Id"])
            except docker.errors.DockerException:
                full = n
            cfgs = (full.get("IPAM") or {}).get("Config") or []
            out.append({
                "id": n["Id"], "short_id": n["Id"][:12], "name": n["Name"], "driver": n.get("Driver"),
                "scope": n.get("Scope"), "internal": n.get("Internal", False),
                "subnet": next((c.get("Subnet") for c in cfgs if c.get("Subnet")), None),
                "gateway": next((c.get("Gateway") for c in cfgs if c.get("Gateway")), None),
                "containers": [{"id": cid, "name": v.get("Name"), "ipv4": v.get("IPv4Address")}
                               for cid, v in (full.get("Containers") or {}).items()],
                "builtin": n["Name"] in BUILTIN,
            })
        return sorted(out, key=lambda x: x["name"])

    def inspect(self, ref: str) -> dict:
        return self.c.api.inspect_network(ref)

    def create(self, spec: dict) -> dict:
        ipam = None
        if spec.get("subnet"):
            ipam = docker.types.IPAMConfig(pool_configs=[
                docker.types.IPAMPool(subnet=spec["subnet"], gateway=spec.get("gateway") or None)])
        n = self.c.networks.create(spec["name"], driver=spec.get("driver") or "bridge", ipam=ipam,
                                   internal=bool(spec.get("internal")), attachable=bool(spec.get("attachable")),
                                   labels=spec.get("labels") or None)
        return {"id": n.id, "name": n.name}

    def remove(self, refs: list[str]) -> list[dict]:
        out = []
        for r in refs:
            try:
                self.c.networks.get(r).remove()
                out.append({"id": r, "ok": True})
            except docker.errors.DockerException as e:
                out.append({"id": r, "ok": False, "error": getattr(e, "explanation", None) or str(e)})
        return out

    def connect(self, ref, container, aliases, ipv4) -> None:
        kw = {}
        if aliases:
            kw["aliases"] = aliases
        if ipv4:
            kw["ipv4_address"] = ipv4
        self.c.networks.get(ref).connect(container, **kw)

    def disconnect(self, ref, container, force) -> None:
        self.c.networks.get(ref).disconnect(container, force=force)

    def prune(self) -> dict:
        r = self.c.networks.prune()
        return {"deleted": r.get("NetworksDeleted") or []}
