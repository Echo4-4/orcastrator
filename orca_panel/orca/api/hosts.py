from __future__ import annotations

import json

from anyio import to_thread
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlmodel import Session, select

from ..db.models import Host, Preference
from ..db.session import get_session
from ..runtime import registry
from ..schemas.models import HostIn

router = APIRouter(tags=["hosts"])


def _check(h: HostIn) -> None:
    if h.kind in ("tcp", "ssh") and not h.url.strip():
        raise HTTPException(422, f"A {h.kind.upper()} host needs a URL")
    if h.kind == "ssh" and h.url.strip().replace("ssh://", "").count("@") == 0:
        raise HTTPException(422, "SSH URLs look like ssh://user@host")


@router.get("/hosts")
def list_hosts(session: Session = Depends(get_session)):
    return session.exec(select(Host).order_by(Host.id)).all()


@router.post("/hosts", status_code=201)
def create_host(body: HostIn, session: Session = Depends(get_session)):
    _check(body)
    if session.exec(select(Host).where(Host.name == body.name)).first():
        raise HTTPException(409, "A host with that name already exists")
    h = Host(**body.model_dump())
    if h.is_default:
        for o in session.exec(select(Host)).all():
            o.is_default = False
            session.add(o)
    session.add(h)
    session.commit()
    session.refresh(h)
    return h


@router.put("/hosts/{host_id}")
def update_host(host_id: int, body: HostIn, session: Session = Depends(get_session)):
    _check(body)
    h = session.get(Host, host_id)
    if not h:
        raise HTTPException(404, "Unknown host")
    for k, v in body.model_dump().items():
        setattr(h, k, v)
    if h.is_default:
        for o in session.exec(select(Host).where(Host.id != host_id)).all():
            o.is_default = False
            session.add(o)
    session.add(h)
    session.commit()
    registry.invalidate(host_id)
    session.refresh(h)
    return h


@router.delete("/hosts/{host_id}")
def delete_host(host_id: int, session: Session = Depends(get_session)):
    h = session.get(Host, host_id)
    if not h:
        raise HTTPException(404, "Unknown host")
    if session.exec(select(Host)).all().__len__() <= 1:
        raise HTTPException(409, "Keep at least one host")
    session.delete(h)
    session.commit()
    registry.invalidate(host_id)
    return {"ok": True}


@router.post("/hosts/test")
async def test_host(body: HostIn):
    """Try a connection without saving it."""
    _check(body)
    rt = registry.transient_runtime(Host(**body.model_dump()))
    try:
        return await to_thread.run_sync(lambda: {**rt.ping(), "ok": True})
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        rt.close()


@router.get("/preferences")
def get_prefs(session: Session = Depends(get_session)):
    return {p.key: json.loads(p.value) for p in session.exec(select(Preference)).all()}


@router.put("/preferences")
def set_prefs(prefs: dict = Body(...), session: Session = Depends(get_session)):
    for k, v in prefs.items():
        row = session.get(Preference, k) or Preference(key=k)
        row.value = json.dumps(v)
        session.add(row)
    session.commit()
    return get_prefs(session)
