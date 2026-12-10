from __future__ import annotations

import io
import json

import docker
from fastapi import APIRouter, Depends, File, Form, UploadFile

from ..jobs import jobs
from ..runtime.docker.runtime import DockerRuntime
from ..schemas.models import PruneImagesReq, PullReq, PushReq, RemoveReq, TagReq
from .deps import call, host_runtime

router = APIRouter(prefix="/images", tags=["images"])


def split_ref(ref: str) -> tuple[str, str]:
    repo, tag = docker.utils.parse_repository_tag(ref)
    return repo, tag or "latest"


@router.get("")
async def list_images(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.images.list)


@router.get("/search")
async def search(term: str, limit: int = 25, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.images.search, term, limit)


@router.post("/pull", status_code=202)
async def pull(req: PullReq, rt: DockerRuntime = Depends(host_runtime)):
    repo, tag = split_ref(req.image)
    auth = req.auth.as_config() if req.auth else None
    job = jobs.start("pull", f"Pull {repo}:{tag}", lambda j: rt.images.pull(j, repo, tag, auth))
    return {"job_id": job.id}


@router.post("/push", status_code=202)
async def push(req: PushReq, rt: DockerRuntime = Depends(host_runtime)):
    """Credentials are used for this request only and never stored."""
    repo, tag = split_ref(req.image)
    auth = req.auth.as_config() if req.auth else None
    job = jobs.start("push", f"Push {repo}:{tag}", lambda j: rt.images.push(j, repo, tag, auth))
    return {"job_id": job.id}


@router.post("/build", status_code=202)
async def build(tag: str = Form(...), dockerfile: str = Form(""), nocache: bool = Form(False),
                buildargs: str = Form("{}"), context: UploadFile | None = File(None),
                rt: DockerRuntime = Depends(host_runtime)):
    """Either paste a Dockerfile, or upload a tar/tar.gz build context that contains one."""
    if not dockerfile.strip() and context is None:
        raise ValueError("Provide a Dockerfile or a build context")
    args = json.loads(buildargs or "{}")
    ctx = io.BytesIO(await context.read()) if context is not None else None
    job = jobs.start("build", f"Build {tag}", lambda j: rt.images.build(j, tag, dockerfile, ctx, args, nocache))
    return {"job_id": job.id}


@router.post("/remove")
async def remove(req: RemoveReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.images.remove, req.ids, req.force)


@router.post("/prune")
async def prune(req: PruneImagesReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.images.prune, not req.all_unused)


@router.get("/{ref:path}/history")
async def history(ref: str, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.images.history, ref)


@router.post("/{ref:path}/tag")
async def tag(ref: str, req: TagReq, rt: DockerRuntime = Depends(host_runtime)):
    await call(rt.images.tag, ref, req.repository, req.tag)
    return {"ok": True}


@router.get("/{ref:path}")
async def inspect(ref: str, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.images.inspect, ref)
