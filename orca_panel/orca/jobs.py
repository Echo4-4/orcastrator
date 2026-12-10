"""In-memory jobs for long operations (pull, build, push, run, compose).

A job runs in a worker thread and emits JSON-able events. Any number of
WebSocket clients can attach, even after it started; they get the history first.
"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from typing import Any, Callable


class Job:
    def __init__(self, kind: str, title: str, loop: asyncio.AbstractEventLoop):
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.title = kind, title
        self.created = time.time()
        self.events: list[dict] = []
        self.done = False
        self.ok: bool | None = None
        self.result: Any = None
        self._loop = loop
        self._lock = threading.Lock()
        self._subs: list[asyncio.Queue] = []
        self.failed_message: str | None = None

    # ---- called from the worker thread
    def emit(self, event: dict) -> None:
        if event.get("type") == "error":
            self.failed_message = event.get("message")
        with self._lock:
            self.events.append(event)
            subs = list(self._subs)
        for q in subs:
            self._loop.call_soon_threadsafe(q.put_nowait, event)

    def _finish(self, ok: bool, result: Any = None, error: str | None = None) -> None:
        self.ok, self.result = ok, result
        final = {"type": "done", "ok": ok, "result": result, "error": error}
        with self._lock:
            self.done = True
            self.events.append(final)
            subs = list(self._subs)
        for q in subs:
            self._loop.call_soon_threadsafe(q.put_nowait, final)

    # ---- called from the event loop
    async def stream(self):
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            history = list(self.events)
            if not self.done:
                self._subs.append(q)
        try:
            for ev in history:
                yield ev
            if history and history[-1].get("type") == "done":
                return
            while True:
                ev = await q.get()
                yield ev
                if ev.get("type") == "done":
                    return
        finally:
            with self._lock:
                if q in self._subs:
                    self._subs.remove(q)

    def summary(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "done": self.done, "ok": self.ok,
                "created": self.created}


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}

    def _gc(self) -> None:
        cutoff = time.time() - 3600
        for jid in [j.id for j in self.jobs.values() if j.done and j.created < cutoff]:
            self.jobs.pop(jid, None)

    def start(self, kind: str, title: str, fn: Callable[[Job], Any]) -> Job:
        self._gc()
        job = Job(kind, title, asyncio.get_running_loop())
        self.jobs[job.id] = job

        def runner() -> None:
            try:
                result = fn(job)
                if job.failed_message:
                    job._finish(False, result, job.failed_message)
                else:
                    job._finish(True, result)
            except Exception as e:  # noqa: BLE001 - surfaced to the client
                msg = getattr(e, "explanation", None) or str(e)
                job.emit({"type": "error", "message": msg})
                job._finish(False, None, msg)

        threading.Thread(target=runner, daemon=True, name=f"job-{job.id}").start()
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)


jobs = JobManager()
