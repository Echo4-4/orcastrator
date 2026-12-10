"""Turn raw daemon stats into compact samples. CPU% needs two points in time, so
the sampler keeps the previous reading per container instead of holding a
blocking stream open (which also makes cancellation trivial)."""
from __future__ import annotations

import time

import docker


class StatsSampler:
    def __init__(self, rt):
        self.rt = rt
        self._prev: dict[str, tuple[float, float]] = {}  # id -> (cpu_total, system_total)

    def _raw(self, cid: str) -> dict:
        api = self.rt.client.api
        try:
            return api.stats(cid, stream=False, one_shot=True)
        except TypeError:  # very old SDK
            return api.stats(cid, stream=False)

    def sample(self, cid: str) -> dict | None:
        try:
            s = self._raw(cid)
        except docker.errors.NotFound:
            self._prev.pop(cid, None)
            return None
        cpu = s.get("cpu_stats") or {}
        total = (cpu.get("cpu_usage") or {}).get("total_usage", 0)
        system = cpu.get("system_cpu_usage", 0)
        ncpu = cpu.get("online_cpus") or len((cpu.get("cpu_usage") or {}).get("percpu_usage") or []) or 1
        prev = self._prev.get(cid)
        if prev is None:
            pre = s.get("precpu_stats") or {}
            prev = ((pre.get("cpu_usage") or {}).get("total_usage", 0), pre.get("system_cpu_usage", 0))
        self._prev[cid] = (total, system)
        d_cpu, d_sys = total - prev[0], system - prev[1]
        cpu_pct = round(d_cpu / d_sys * ncpu * 100, 2) if d_sys > 0 and d_cpu >= 0 else 0.0

        mem = s.get("memory_stats") or {}
        st = mem.get("stats") or {}
        used = mem.get("usage", 0) - (st.get("inactive_file") or st.get("total_inactive_file") or st.get("cache") or 0)
        limit = mem.get("limit", 0)

        rx = tx = 0
        for n in (s.get("networks") or {}).values():
            rx += n.get("rx_bytes", 0)
            tx += n.get("tx_bytes", 0)
        rd = wr = 0
        for e in ((s.get("blkio_stats") or {}).get("io_service_bytes_recursive") or []):
            op = (e.get("op") or "").lower()
            if op == "read":
                rd += e.get("value", 0)
            elif op == "write":
                wr += e.get("value", 0)
        return {"id": cid, "ts": time.time(), "cpu": cpu_pct, "mem": max(used, 0), "mem_limit": limit,
                "mem_pct": round(max(used, 0) / limit * 100, 2) if limit else 0.0,
                "net_rx": rx, "net_tx": tx, "blk_read": rd, "blk_write": wr,
                "pids": (s.get("pids_stats") or {}).get("current")}
