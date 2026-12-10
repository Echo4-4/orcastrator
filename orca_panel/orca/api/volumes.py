from __future__ import annotations

from fastapi import APIRouter, Depends

from ..runtime.docker.runtime import DockerRuntime
from ..schemas.models import RemoveReq, VolumeCreate
from .deps import call, host_runtime

router = APIRouter(prefix="/volumes", tags=["volumes"])


@router.get("")
async def list_volumes(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.volumes.list)


@router.post("", status_code=201)
async def create(req: VolumeCreate, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.volumes.create, req.name, req.driver, req.labels, req.driver_opts)


@router.post("/remove")
async def remove(req: RemoveReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.volumes.remove, req.ids, req.force)


@router.post("/prune")
async def prune(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.volumes.prune)


@router.get("/{name}")
async def inspect(name: str, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.volumes.inspect, name)
