"""WebSocket channels. All require ?token= and a same-origin (or allow-listed) Origin."""
from __future__ import annotations

import asyncio
import json
import threading

from anyio import to_thread
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlmodel import Session

from ..auth import ws_guard
from ..db.models import Host
from ..db.session import engine
from ..jobs import jobs
from ..runtime.registry import get_runtime
from ..streams import iterate_in_thread

router = APIRouter()


def _runtime(host_id: int):
    with Session(engine()) as s:
        h = s.get(Host, host_id)
        return get_runtime(h) if h else None


async def _open(ws: WebSocket, host_id: int):
    if not await ws_guard(ws):
        return None
    rt = _runtime(host_id)
    if rt is None:
        await ws.close(code=4404, reason="unknown host")
    return rt


async def _fail(ws: WebSocket, e: Exception) -> None:
    msg = getattr(e, "explanation", None) or str(e)
    try:
        await ws.send_json({"type": "error", "message": msg})
        await ws.close(code=1011)
    except Exception:  # noqa: BLE001
        pass


async def _watch_disconnect(ws: WebSocket, done: asyncio.Event) -> None:
    """Receive loop that only notices disconnects (for server-push sockets)."""
    try:
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        done.set()


# ------------------------------------------------------------------- logs
@router.websocket("/ws/hosts/{host_id}/logs/{ref}")
async def logs(ws: WebSocket, host_id: int, ref: str, tail: int = 200, timestamps: bool = False, since: int | None = None):
    rt = await _open(ws, host_id)
    if rt is None:
        return
    client = rt.stream_client()

    def make():
        ct = client.containers.get(ref)
        kw = dict(stream=True, follow=True, timestamps=timestamps, tail=tail if tail >= 0 else "all")
        if since:
            kw["since"] = since
        return ct.logs(**kw)

    gone = asyncio.Event()
    watcher = asyncio.create_task(_watch_disconnect(ws, gone))
    buf = b""
    try:
        async for chunk in iterate_in_thread(make, client.close):
            buf += chunk
            *lines, buf = buf.split(b"\n")
            if lines:
                await ws.send_json({"type": "lines", "lines": [l.decode("utf-8", "replace").rstrip("\r") for l in lines]})
            if gone.is_set():
                break
        if buf:
            await ws.send_json({"type": "lines", "lines": [buf.decode("utf-8", "replace")]})
        await ws.send_json({"type": "end"})  # container stopped / stream finished
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        await _fail(ws, e)
    finally:
        watcher.cancel()
        client.close()


# ------------------------------------------------------------------ stats
async def _stats_loop(ws: WebSocket, rt, ids_fn, interval: float) -> None:
    gone = asyncio.Event()
    watcher = asyncio.create_task(_watch_disconnect(ws, gone))
    try:
        while not gone.is_set():
            ids = await to_thread.run_sync(ids_fn)
            results = await asyncio.gather(*[to_thread.run_sync(rt.stats.sample, i) for i in ids[:30]])
            await ws.send_json({"type": "stats", "samples": [r for r in results if r]})
            try:
                await asyncio.wait_for(gone.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        await _fail(ws, e)
    finally:
        watcher.cancel()


@router.websocket("/ws/hosts/{host_id}/stats/{ref}")
async def stats_one(ws: WebSocket, host_id: int, ref: str):
    rt = await _open(ws, host_id)
    if rt:
        await _stats_loop(ws, rt, lambda: [rt.client.api.inspect_container(ref)["Id"]], 1.0)


@router.websocket("/ws/hosts/{host_id}/stats")
async def stats_all(ws: WebSocket, host_id: int):
    rt = await _open(ws, host_id)
    if rt:
        await _stats_loop(ws, rt, lambda: [c["Id"] for c in rt.client.api.containers()], 2.0)


# -------------------------------------------------------------------- jobs
@router.websocket("/ws/jobs/{job_id}")
async def job_stream(ws: WebSocket, job_id: str):
    if not await ws_guard(ws):
        return
    job = jobs.get(job_id)
    if not job:
        await ws.close(code=4404, reason="unknown job")
        return
    gone = asyncio.Event()
    watcher = asyncio.create_task(_watch_disconnect(ws, gone))
    try:
        async for ev in job.stream():
            await ws.send_json(ev)
            if gone.is_set():
                break
        await ws.close()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        watcher.cancel()


# ------------------------------------------------------------------ events
@router.websocket("/ws/hosts/{host_id}/events")
async def events(ws: WebSocket, host_id: int):
    rt = await _open(ws, host_id)
    if rt is None:
        return
    client = rt.stream_client()
    gone = asyncio.Event()
    watcher = asyncio.create_task(_watch_disconnect(ws, gone))
    try:
        async for ev in iterate_in_thread(lambda: client.events(decode=True), client.close):
            a = ev.get("Actor") or {}
            attrs = a.get("Attributes") or {}
            await ws.send_json({"type": "event", "time": ev.get("timeNano", 0) / 1e9 or ev.get("time"),
                                "kind": ev.get("Type"), "action": ev.get("Action"), "id": a.get("ID"),
                                "name": attrs.get("name"), "image": attrs.get("image"), "attrs": attrs})
            if gone.is_set():
                break
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        await _fail(ws, e)
    finally:
        watcher.cancel()
        client.close()


# -------------------------------------------------------------------- exec
@router.websocket("/ws/hosts/{host_id}/exec/{ref}")
async def exec_shell(ws: WebSocket, host_id: int, ref: str, cmd: str = "", user: str = "", workdir: str = "",
                     cols: int = 100, rows: int = 30):
    """Client -> server JSON: {type:'input',data} | {type:'resize',cols,rows}.
    Server -> client: binary frames (terminal output) and JSON {type:'exit',code}."""
    rt = await _open(ws, host_id)
    if rt is None:
        return
    client = rt.stream_client()
    loop = asyncio.get_running_loop()
    sock = None
    try:
        api = client.api
        argv = cmd.split() if cmd else ["/bin/sh", "-c", "[ -x /bin/bash ] && exec /bin/bash || exec /bin/sh"]
        ex = await to_thread.run_sync(lambda: api.exec_create(
            ref, argv, stdin=True, tty=True, user=user or None, workdir=workdir or None,
            environment=["TERM=xterm-256color"]))
        raw = await to_thread.run_sync(lambda: api.exec_start(ex["Id"], tty=True, socket=True))
        sock = getattr(raw, "_sock", raw)
        await to_thread.run_sync(lambda: api.exec_resize(ex["Id"], height=rows, width=cols))

        stop = threading.Event()
        q: asyncio.Queue = asyncio.Queue()

        def reader() -> None:
            try:
                while not stop.is_set():
                    data = sock.recv(4096)
                    if not data:
                        break
                    loop.call_soon_threadsafe(q.put_nowait, data)
            except OSError:
                pass
            finally:
                loop.call_soon_threadsafe(q.put_nowait, None)

        threading.Thread(target=reader, daemon=True).start()

        async def pump_out() -> None:
            while True:
                data = await q.get()
                if data is None:
                    return
                await ws.send_bytes(data)

        async def pump_in() -> None:
            while True:
                msg = json.loads(await ws.receive_text())
                if msg.get("type") == "input":
                    await to_thread.run_sync(sock.sendall, msg["data"].encode())
                elif msg.get("type") == "resize":
                    await to_thread.run_sync(lambda: api.exec_resize(ex["Id"], height=int(msg["rows"]), width=int(msg["cols"])))

        out, inp = asyncio.create_task(pump_out()), asyncio.create_task(pump_in())
        await asyncio.wait({out, inp}, return_when=asyncio.FIRST_COMPLETED)
        stop.set()
        if out.done():
            code = (await to_thread.run_sync(lambda: api.exec_inspect(ex["Id"]))).get("ExitCode")
            try:
                await ws.send_json({"type": "exit", "code": code})
            except Exception:  # noqa: BLE001
                pass
        for t in (out, inp):
            t.cancel()
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        await _fail(ws, e)
    finally:
        try:
            if sock is not None:
                sock.close()
        except Exception:  # noqa: BLE001
            pass
        client.close()
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass
