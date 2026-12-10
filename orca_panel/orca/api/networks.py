from __future__ import annotations

from fastapi import APIRouter, Depends

from ..runtime.docker.runtime import DockerRuntime
from ..schemas.models import NetworkConnect, NetworkCreate, NetworkDisconnect, RemoveReq
from .deps import call, host_runtime

router = APIRouter(prefix="/networks", tags=["networks"])


@router.get("")
async def list_networks(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.networks.list)


@router.post("", status_code=201)
async def create(req: NetworkCreate, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.networks.create, req.model_dump())


@router.post("/remove")
async def remove(req: RemoveReq, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.networks.remove, req.ids)


@router.post("/prune")
async def prune(rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.networks.prune)


@router.get("/{ref}")
async def inspect(ref: str, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.networks.inspect, ref)


@router.post("/{ref}/connect")
async def connect(ref: str, req: NetworkConnect, rt: DockerRuntime = Depends(host_runtime)):
    await call(rt.networks.connect, ref, req.container, req.aliases, req.ipv4)
    return {"ok": True}


@router.post("/{ref}/disconnect")
async def disconnect(ref: str, req: NetworkDisconnect, rt: DockerRuntime = Depends(host_runtime)):
    await call(rt.networks.disconnect, ref, req.container, req.force)
    return {"ok": True}
