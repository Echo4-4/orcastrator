"""Bridge blocking iterators (docker SDK streams) into async generators."""
from __future__ import annotations

import asyncio
import threading
from typing import Any, AsyncIterator, Callable, Iterator

_END = object()


async def iterate_in_thread(make_iter: Callable[[], Iterator[Any]], close: Callable[[], None] | None = None) -> AsyncIterator[Any]:
    """Run `make_iter()` in a daemon thread and yield its items.

    On cancel/exit `close()` is called. For docker streams `close` should close the
    dedicated client, which breaks the socket and unblocks the thread.
    """
    loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue(maxsize=2000)
    stop = threading.Event()

    def put(item: Any) -> bool:
        try:
            asyncio.run_coroutine_threadsafe(q.put(item), loop).result(timeout=10)
            return True
        except Exception:  # loop closed or consumer gone
            return False

    def worker() -> None:
        try:
            for item in make_iter():
                if stop.is_set() or not put(item):
                    break
        except Exception as e:  # noqa: BLE001
            if not stop.is_set():
                put(e)
        finally:
            put(_END)

    threading.Thread(target=worker, daemon=True).start()
    try:
        while True:
            item = await q.get()
            if item is _END:
                return
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        stop.set()
        if close:
            try:
                close()
            except Exception:  # noqa: BLE001
                pass
