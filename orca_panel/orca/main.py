from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import docker
import requests
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth
from .api import containers, hosts, images, networks, stacks, system, volumes
from .config import settings
from .db.session import init_db
from .jobs import jobs
from .ws import endpoints as ws_endpoints

log = logging.getLogger("orca")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Orca", version="0.1.0", lifespan=lifespan)

# ------------------------------------------------------------------ errors
def _err(status: int, msg: str) -> JSONResponse:
    return JSONResponse({"detail": msg}, status_code=status)


@app.exception_handler(docker.errors.NotFound)
async def _nf(_r, e):
    return _err(404, getattr(e, "explanation", None) or str(e))


@app.exception_handler(docker.errors.APIError)
async def _api(_r, e):
    code = e.response.status_code if e.response is not None else 500
    return _err(code if 400 <= code < 600 else 500, getattr(e, "explanation", None) or str(e))


@app.exception_handler(docker.errors.DockerException)
async def _dk(_r, e):
    return _err(502, f"Cannot reach the Docker host: {e}")


@app.exception_handler(requests.exceptions.RequestException)
async def _rq(_r, e):
    return _err(502, f"Cannot reach the Docker host: {e}")


@app.exception_handler(ValueError)
async def _ve(_r, e):
    return _err(400, str(e))


# -------------------------------------------------------------------- routes
@app.get("/api/health")
def health():
    return {"ok": True, "name": "orca", "version": app.version}


@app.get("/api/session", dependencies=[Depends(auth.require_token)])
def session_check():
    return {"ok": True}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(auth.require_token)])
def job_info(job_id: str):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "Unknown job")
    return {**j.summary(), "events": j.events[-500:]}


protected = [Depends(auth.require_token)]
app.include_router(hosts.router, prefix="/api", dependencies=protected)
for r in (containers, images, volumes, networks, system, stacks):
    app.include_router(r.router, prefix="/api/hosts/{host_id}", dependencies=protected)
app.include_router(ws_endpoints.router)

# ------------------------------------------------- built frontend (optional)
_static = Path(__file__).parent / "static"
if _static.is_dir():
    app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str, request: Request):
        if path.startswith(("api/", "ws/")):
            raise HTTPException(404)
        f = (_static / path).resolve()
        if path and f.is_file() and _static.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(_static / "index.html")


def cli() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    tok = auth.token()
    shown_host = "127.0.0.1" if settings.host in ("0.0.0.0", "::") else settings.host
    print(f"\n  Orca is starting on http://{settings.host}:{settings.port}")
    print(f"  Open: http://{shown_host}:{settings.port}/?token={tok}\n")
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        print("  WARNING: Orca is reachable from the network. Anyone with the token controls your Docker host.\n"
              "           Put it behind HTTPS (e.g. a reverse proxy).\n")
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning")


if __name__ == "__main__":
    cli()
