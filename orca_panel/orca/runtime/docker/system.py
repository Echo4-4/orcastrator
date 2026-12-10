from __future__ import annotations

from ..base import SystemService


class DockerSystem(SystemService):
    def __init__(self, rt):
        self.rt = rt

    @property
    def c(self):
        return self.rt.client

    def info(self) -> dict:
        i, v = self.c.info(), self.c.version()
        return {
            "version": v.get("Version"), "api_version": v.get("ApiVersion"), "min_api_version": v.get("MinAPIVersion"),
            "go_version": v.get("GoVersion"), "git_commit": v.get("GitCommit"),
            "os": i.get("OperatingSystem"), "os_type": i.get("OSType"), "arch": i.get("Architecture"),
            "kernel": i.get("KernelVersion"), "name": i.get("Name"), "cpus": i.get("NCPU"),
            "memory": i.get("MemTotal"), "storage_driver": i.get("Driver"), "root_dir": i.get("DockerRootDir"),
            "cgroup": f"{i.get('CgroupDriver')} v{i.get('CgroupVersion')}",
            "containers": i.get("Containers"), "running": i.get("ContainersRunning"),
            "paused": i.get("ContainersPaused"), "stopped": i.get("ContainersStopped"),
            "images": i.get("Images"), "swarm": (i.get("Swarm") or {}).get("LocalNodeState"),
            "warnings": i.get("Warnings") or [],
        }

    def df(self) -> dict:
        d = self.c.api.df()
        images, containers = d.get("Images") or [], d.get("Containers") or []
        volumes, cache = d.get("Volumes") or [], d.get("BuildCache") or []
        img_size = sum(i.get("Size", 0) for i in images)
        img_rec = sum(i.get("Size", 0) for i in images if not i.get("Containers"))
        ct_size = sum(c.get("SizeRw") or 0 for c in containers)
        ct_rec = sum(c.get("SizeRw") or 0 for c in containers if c.get("State") != "running")
        vol_size = sum(max((v.get("UsageData") or {}).get("Size", 0), 0) for v in volumes)
        vol_rec = sum(max((v.get("UsageData") or {}).get("Size", 0), 0) for v in volumes
                      if (v.get("UsageData") or {}).get("RefCount", 0) == 0)
        bc_size = sum(b.get("Size", 0) for b in cache)
        bc_rec = sum(b.get("Size", 0) for b in cache if not b.get("InUse"))
        row = lambda n, total, active, size, rec: {"type": n, "total": total, "active": active, "size": size, "reclaimable": rec}  # noqa: E731
        rows = [
            row("Images", len(images), sum(1 for i in images if i.get("Containers")), img_size, img_rec),
            row("Containers", len(containers), sum(1 for c in containers if c.get("State") == "running"), ct_size, ct_rec),
            row("Volumes", len(volumes), sum(1 for v in volumes if (v.get("UsageData") or {}).get("RefCount", 0) > 0), vol_size, vol_rec),
            row("Build cache", len(cache), sum(1 for b in cache if b.get("InUse")), bc_size, bc_rec),
        ]
        return {"rows": rows, "total": sum(r["size"] for r in rows), "reclaimable": sum(r["reclaimable"] for r in rows)}

    def prune(self, containers, images, networks, volumes, all_images) -> dict:
        res, reclaimed = {}, 0
        if containers:
            r = self.c.containers.prune()
            res["containers"] = len(r.get("ContainersDeleted") or [])
            reclaimed += r.get("SpaceReclaimed", 0)
        if images:
            r = self.c.images.prune(filters={"dangling": not all_images})
            res["images"] = len(r.get("ImagesDeleted") or [])
            reclaimed += r.get("SpaceReclaimed", 0)
        if networks:
            res["networks"] = len(self.c.networks.prune().get("NetworksDeleted") or [])
        if volumes:
            r = self.c.volumes.prune()
            res["volumes"] = len(r.get("VolumesDeleted") or [])
            reclaimed += r.get("SpaceReclaimed", 0)
        return {"removed": res, "space_reclaimed": reclaimed}
