from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor

import docker

from ..base import ImageService
from .util import norm_progress


class DockerImages(ImageService):
    def __init__(self, rt):
        self.rt = rt
        self._layers: dict[str, int] = {}  # image ids are immutable, so this cache never goes stale

    @property
    def c(self):
        return self.rt.client

    def _layer_count(self, image_id: str) -> int | None:
        if image_id not in self._layers:
            try:
                self._layers[image_id] = len(self.c.api.inspect_image(image_id)["RootFS"].get("Layers") or [])
            except docker.errors.DockerException:
                return None
        return self._layers[image_id]

    def list(self) -> list[dict]:
        raw = self.c.api.images()
        ids = [r["Id"] for r in raw]
        with ThreadPoolExecutor(max_workers=8) as pool:
            layers = dict(zip(ids, pool.map(self._layer_count, ids)))
        return [{
            "id": r["Id"], "short_id": r["Id"].replace("sha256:", "")[:12],
            "tags": [t for t in (r.get("RepoTags") or []) if t != "<none>:<none>"],
            "digests": r.get("RepoDigests") or [],
            "size": r.get("Size"), "created": r.get("Created"),
            "containers": r.get("Containers", -1), "layers": layers.get(r["Id"]),
        } for r in sorted(raw, key=lambda x: -x.get("Created", 0))]

    def inspect(self, ref: str) -> dict:
        return self.c.api.inspect_image(ref)

    def history(self, ref: str) -> list[dict]:
        return self.c.api.history(ref)

    def tag(self, ref: str, repository: str, tag: str) -> None:
        if not self.c.api.tag(ref, repository, tag or "latest"):
            raise ValueError("Tagging failed")

    def remove(self, refs: list[str], force: bool = False) -> list[dict]:
        out = []
        for r in refs:
            try:
                self.c.images.remove(r, force=force)
                out.append({"id": r, "ok": True})
            except docker.errors.DockerException as e:
                out.append({"id": r, "ok": False, "error": getattr(e, "explanation", None) or str(e)})
        return out

    def prune(self, dangling_only: bool = True) -> dict:
        r = self.c.images.prune(filters={"dangling": dangling_only})
        return {"deleted": [d.get("Deleted") or d.get("Untagged") for d in r.get("ImagesDeleted") or []],
                "space_reclaimed": r.get("SpaceReclaimed", 0)}

    def search(self, term: str, limit: int = 25) -> list[dict]:
        return [{"name": r["name"], "description": r.get("description", ""), "stars": r.get("star_count", 0),
                 "official": r.get("is_official", False)} for r in self.c.images.search(term, limit=limit)]

    # ---- streaming operations (run inside a job thread)
    def _drain(self, job, stream) -> None:
        for ev in stream:
            job.emit(norm_progress(ev))

    def pull(self, job, repository: str, tag: str, auth: dict | None) -> dict:
        self._drain(job, self.c.api.pull(repository, tag=tag or "latest", stream=True, decode=True, auth_config=auth))
        return {"image": f"{repository}:{tag or 'latest'}"}

    def push(self, job, repository: str, tag: str, auth: dict | None) -> dict:
        self._drain(job, self.c.api.push(repository, tag=tag or None, stream=True, decode=True, auth_config=auth))
        return {"image": f"{repository}:{tag}" if tag else repository}

    def build(self, job, tag, dockerfile, context, buildargs, nocache) -> dict:
        kw = dict(tag=tag, buildargs=buildargs or None, nocache=nocache, rm=True, decode=True)
        if context is not None:
            stream = self.c.api.build(fileobj=context, custom_context=True, encoding="gzip" if _is_gzip(context) else None, **kw)
        else:
            stream = self.c.api.build(fileobj=io.BytesIO((dockerfile or "").encode()), **kw)
        self._drain(job, stream)
        return {"image": tag}


def _is_gzip(f) -> bool:
    pos = f.tell()
    magic = f.read(2)
    f.seek(pos)
    return magic == b"\x1f\x8b"
