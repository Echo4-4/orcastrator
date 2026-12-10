from __future__ import annotations

import time
from datetime import datetime, timezone


def iso_to_ts(s: str | None) -> float | None:
    if not s or s.startswith("0001-"):
        return None
    try:
        s = s.rstrip("Z")
        if "." in s:
            head, frac = s.split(".", 1)
            s = f"{head}.{frac[:6]}"
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def uptime_seconds(started_at: str | None) -> int | None:
    ts = iso_to_ts(started_at)
    return max(0, int(time.time() - ts)) if ts else None


def norm_progress(ev: dict) -> dict:
    """Normalise a pull/push/build stream line to {type: progress|log|error}."""
    if ev.get("error"):
        return {"type": "error", "message": ev["error"]}
    if "stream" in ev:
        return {"type": "log", "text": ev["stream"]}
    if "status" in ev:
        d = ev.get("progressDetail") or {}
        return {"type": "progress", "id": ev.get("id"), "status": ev["status"],
                "current": d.get("current"), "total": d.get("total")}
    if "aux" in ev:
        return {"type": "aux", "aux": ev["aux"]}
    return {"type": "log", "text": str(ev)}
