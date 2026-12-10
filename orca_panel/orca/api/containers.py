from __future__ import annotations

import io
import tarfile

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse

from ..jobs import jobs
from ..runtime.docker.runtime import DockerRuntime
from ..schemas.models import ActionReq, CommitReq, RenameReq, RunSpec
from .deps import call, host_runtime

router = APIRouter(prefix="/containers", tags=["containers"])


@router.get("")
async def list_containers(all: bool = True, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.containers.list, all)


@router.post("/run", status_code=202)
async def run_container(spec: RunSpec, rt: DockerRuntime = Depends(host_runtime)):
    """Starts a job (pull if needed, create, start). Follow it on /ws/jobs/{id}."""
    job = jobs.start("run", f"Run {spec.image}", lambda j: rt.containers.run(spec.model_dump(), j))
    return {"job_id": job.id}


@router.post("/actions")
async def bulk_action(req: ActionReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.containers.action, req.ids, req.action, req.force, req.volumes)


@router.post("/prune")
async def prune(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.containers.prune)


@router.get("/{ref}")
async def inspect(ref: str, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.containers.inspect, ref)


@router.post("/{ref}/rename")
async def rename(ref: str, req: RenameReq, rt: DockerRuntime = Depends(host_runtime)):
    await call(rt.containers.rename, ref, req.name)
    return {"ok": True}


@router.post("/{ref}/commit")
async def commit(ref: str, req: CommitReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.containers.commit, ref, req.repository, req.tag, req.message, req.author, req.pause)


@router.get("/{ref}/archive")
def download(ref: str, path: str = Query(...), rt: DockerRuntime = Depends(host_runtime)):
    """docker cp out of the container. Returns a tar stream."""
    name = (path.rstrip("/").split("/")[-1] or "root") + ".tar"
    return StreamingResponse(rt.containers.get_archive(ref, path), media_type="application/x-tar",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.put("/{ref}/archive")
async def upload(ref: str, path: str = Query(..., description="destination directory"),
                 file: UploadFile = File(...), rt: DockerRuntime = Depends(host_runtime)):
    """docker cp into the container. A .tar is extracted as-is; any other file is wrapped."""
    data = await file.read()
    if not (file.filename or "").endswith(".tar"):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            info = tarfile.TarInfo(name=file.filename or "upload")
            info.size = len(data)
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(data))
        data = buf.getvalue()
    await call(rt.containers.put_archive, ref, path, data)
    return {"ok": True}
