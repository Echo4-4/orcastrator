"""Access-token auth for REST and WebSockets, plus a WebSocket origin check.

A Docker control panel is root on the host, so every endpoint except /api/health
requires the token, and browsers on other origins cannot open sockets.
"""
from __future__ import annotations

import secrets
from urllib.parse import urlparse

from fastapi import HTTPException, Request, WebSocket

from .config import settings

_token: str | None = None


def token() -> str:
    global _token
    if _token is None:
        _token = settings.load_token()
    return _token


def reset_token_cache() -> None:
    global _token
    _token = None


def _valid(candidate: str | None) -> bool:
    return bool(candidate) and secrets.compare_digest(candidate.encode(), token().encode())


def require_token(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    cand = auth[7:] if auth.lower().startswith("bearer ") else request.headers.get("x-orca-token")
    if not _valid(cand):
        raise HTTPException(401, "Missing or invalid access token")


def origin_ok(origin: str | None, host_header: str | None) -> bool:
    if not origin:  # non-browser clients (curl, scripts) send no Origin
        return True
    if origin in settings.extra_origins:
        return True
    return urlparse(origin).netloc == (host_header or "")


async def ws_guard(ws: WebSocket) -> bool:
    """Accept the socket only if origin and token check out. Returns False if refused."""
    if not origin_ok(ws.headers.get("origin"), ws.headers.get("host")):
        await ws.close(code=4403, reason="origin not allowed")
        return False
    if not _valid(ws.query_params.get("token")):
        await ws.close(code=4401, reason="invalid token")
        return False
    await ws.accept()
    return True
