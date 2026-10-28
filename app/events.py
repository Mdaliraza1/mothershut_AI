"""Live updates for the screens (Server-Sent Events).

Anything that changes restaurant data calls bump(). Each open screen keeps one connection; the server
checks a cheap change stamp a few times a second and, only when something changed, rebuilds that
screen's data and sends it if it is actually different. No change -> nothing is sent, nothing redraws.

The stamp also includes a small file in data/, so changes made by another process (the terminal
waiter) reach the screens too.
"""
import asyncio
import hashlib
import json
import threading
import time
from typing import Callable

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from app.config import DATA_DIR

_FLAG = DATA_DIR / ".changed"
_lock = threading.Lock()
_version = 0

CHECK_EVERY_S = 0.3
# Rebuild at least this often anyway, for things that change with time (e.g. "about 5 more minutes").
REFRESH_EVERY_S = 30
HEARTBEAT_EVERY_S = 15


def bump() -> None:
    """Something changed: tell every open screen to check."""
    global _version
    with _lock:
        _version += 1
    try:
        _FLAG.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def _stamp() -> tuple:
    try:
        mtime = _FLAG.stat().st_mtime_ns
    except OSError:
        mtime = 0
    return _version, mtime


def stream(request: Request, build: Callable[[], object]) -> StreamingResponse:
    """An SSE response that sends build()'s result whenever it changes."""

    async def events():
        last_stamp, last_hash = None, None
        last_build = last_beat = 0.0
        yield "retry: 2000\n\n"  # browser reconnects after 2 s if the connection drops
        while not await request.is_disconnected():
            now = time.monotonic()
            stamp = _stamp()
            if stamp != last_stamp or now - last_build > REFRESH_EVERY_S:
                last_stamp, last_build = stamp, now
                payload = json.dumps(await run_in_threadpool(build), ensure_ascii=False, default=str)
                digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
                if digest != last_hash:
                    last_hash, last_beat = digest, now
                    yield f"data: {payload}\n\n"
            if now - last_beat > HEARTBEAT_EVERY_S:
                last_beat = now
                yield ": ping\n\n"  # keeps proxies from closing an idle connection
            await asyncio.sleep(CHECK_EVERY_S)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
