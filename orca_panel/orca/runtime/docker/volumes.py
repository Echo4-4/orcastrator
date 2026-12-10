from __future__ import annotations

import docker

from ..base import VolumeService


class DockerVolumes(VolumeService):
    def __init__(self, rt):
        self.rt = rt

    @property
    def c(self):
        return self.rt.client

    def list(self) -> list[dict]:
        vols = (self.c.api.volumes() or {}).get("Volumes") or []
        usage = {}
        try:  # sizes only come from /system/df and can be slow on big hosts
            for v in (self.c.api.df().get("Volumes") or []):
                usage[v["Name"]] = (v.get("UsageData") or {}).get("Size", -1)
        except docker.errors.DockerException:
            pass
        users: dict[str, list[str]] = {}
        for ct in self.c.api.containers(all=True):
            for m in ct.get("Mounts") or []:
                if m.get("Type") == "volume" and m.get("Name"):
                    users.setdefault(m["Name"], []).append((ct.get("Names") or ["/?"])[0].lstrip("/"))
        return sorted([{
            "name": v["Name"], "driver": v.get("Driver"), "mountpoint": v.get("Mountpoint"),
            "scope": v.get("Scope"), "created": v.get("CreatedAt"), "labels": v.get("Labels") or {},
            "size": (lambda s: None if s in (None, -1) else s)(usage.get(v["Name"])),
            "containers": users.get(v["Name"], []), "in_use": bool(users.get(v["Name"])),
        } for v in vols], key=lambda v: v["name"])

    def inspect(self, name: str) -> dict:
        return self.c.api.inspect_volume(name)

    def create(self, name, driver, labels, driver_opts) -> dict:
        v = self.c.volumes.create(name=name or None, driver=driver or "local", labels=labels or None,
                                  driver_opts=driver_opts or None)
        return {"name": v.name}

    def remove(self, names, force=False) -> list[dict]:
        out = []
        for n in names:
            try:
                self.c.volumes.get(n).remove(force=force)
                out.append({"id": n, "ok": True})
            except docker.errors.DockerException as e:
                out.append({"id": n, "ok": False, "error": getattr(e, "explanation", None) or str(e)})
        return out

    def prune(self) -> dict:
        r = self.c.volumes.prune()
        return {"deleted": r.get("VolumesDeleted") or [], "space_reclaimed": r.get("SpaceReclaimed", 0)}
