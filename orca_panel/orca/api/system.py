from __future__ import annotations

from fastapi import APIRouter, Depends

from ..runtime.docker.compose import compose_available
from ..runtime.docker.runtime import DockerRuntime
from ..schemas.models import SystemPruneReq
from .deps import call, host_runtime

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/info")
async def info(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.system.info)


@router.get("/df")
async def df(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.system.df)


@router.get("/ping")
async def ping(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.ping)


@router.get("/capabilities")
async def capabilities():
    return {"compose": await call(compose_available)}


@router.post("/prune")
async def prune(req: SystemPruneReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.system.prune, req.containers, req.images, req.networks, req.volumes, req.all_images)
