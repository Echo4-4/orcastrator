from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..db.models import Host, Stack, StackRevision
from ..db.session import get_session
from ..jobs import jobs
from ..runtime.docker.compose import project_name
from ..runtime.docker.runtime import DockerRuntime
from ..schemas.models import StackAction, StackDeploy, StackValidate
from .deps import call, host_runtime

router = APIRouter(prefix="/stacks", tags=["stacks"])


def _saved(session: Session, host_id: int, name: str) -> Stack | None:
    return session.exec(select(Stack).where(Stack.host_id == host_id, Stack.name == name)).first()


@router.get("")
async def list_stacks(host_id: int, rt: DockerRuntime = Depends(host_runtime), session: Session = Depends(get_session)):
    deployed = {s["name"]: s for s in await call(rt.stacks.list_deployed)}
    saved = {s.name: s for s in session.exec(select(Stack).where(Stack.host_id == host_id)).all()}
    out = []
    for name in sorted(set(deployed) | set(saved)):
        d = deployed.get(name, {"name": name, "state": "defined", "services": []})
        out.append({**d, "managed": name in saved,
                    "updated_at": saved[name].updated_at.isoformat() if name in saved else None})
    return out


@router.post("/validate")
async def validate(req: StackValidate, rt: DockerRuntime = Depends(host_runtime)):
    return await call(rt.stacks.validate, req.compose_yaml)


@router.post("", status_code=202)
async def deploy(host_id: int, req: StackDeploy, rt: DockerRuntime = Depends(host_runtime),
                 session: Session = Depends(get_session)):
    name = project_name(req.name)
    check = await call(rt.stacks.validate, req.compose_yaml)
    if not check["ok"]:
        raise HTTPException(422, "; ".join(check["errors"]))
    stack = _saved(session, host_id, name)
    if stack:
        if stack.compose_yaml != req.compose_yaml:
            session.add(StackRevision(stack_id=stack.id, compose_yaml=stack.compose_yaml))
        stack.compose_yaml, stack.env_json = req.compose_yaml, json.dumps(req.env)
        stack.updated_at = datetime.now(timezone.utc)
    else:
        stack = Stack(host_id=host_id, name=name, compose_yaml=req.compose_yaml, env_json=json.dumps(req.env))
    session.add(stack)
    session.commit()
    job = jobs.start("stack", f"Deploy {name}", lambda j: rt.stacks.run(j, name, req.compose_yaml, req.env, "up"))
    return {"job_id": job.id, "name": name}


@router.get("/{name}")
def get_stack(host_id: int, name: str, session: Session = Depends(get_session)):
    s = _saved(session, host_id, name)
    if not s:
        raise HTTPException(404, "No saved definition for this stack")
    revs = session.exec(select(StackRevision).where(StackRevision.stack_id == s.id)
                        .order_by(StackRevision.id.desc())).all()
    return {"name": s.name, "compose_yaml": s.compose_yaml, "env": json.loads(s.env_json),
            "revisions": [{"id": r.id, "created_at": r.created_at.isoformat()} for r in revs]}


@router.post("/{name}/action", status_code=202)
async def action(host_id: int, name: str, req: StackAction, rt: DockerRuntime = Depends(host_runtime),
                 session: Session = Depends(get_session)):
    s = _saved(session, host_id, name)
    if not s:
        raise HTTPException(404, "Orca only controls stacks it deployed (no saved compose file for this one)")
    env = json.loads(s.env_json)
    job = jobs.start("stack", f"{req.action} {name}",
                     lambda j: rt.stacks.run(j, name, s.compose_yaml, env, req.action, req.volumes))
    return {"job_id": job.id}


@router.delete("/{name}")
def forget(host_id: int, name: str, session: Session = Depends(get_session)):
    """Forget the saved definition. Does not touch running containers (use action=down first)."""
    s = _saved(session, host_id, name)
    if s:
        for r in session.exec(select(StackRevision).where(StackRevision.stack_id == s.id)).all():
            session.delete(r)
        session.delete(s)
        session.commit()
    return {"ok": True}
