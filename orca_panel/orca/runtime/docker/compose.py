"""Stacks via the `docker compose` CLI (the Docker SDK has no Compose support)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from ..base import StackService

ACTIONS = {"up": ["up", "-d", "--remove-orphans"], "start": ["start"], "stop": ["stop"],
           "restart": ["restart"], "down": ["down", "--remove-orphans"]}


def project_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9_-]", "", name.lower())
    if not n or not n[0].isalnum():
        raise ValueError("Stack names must start with a letter or digit (a-z, 0-9, - and _ allowed)")
    return n


def compose_available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "compose", "version"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class DockerStacks(StackService):
    def __init__(self, rt):
        self.rt = rt

    def validate(self, yaml_text: str) -> dict:
        try:
            doc = yaml.safe_load(yaml_text)
        except yaml.YAMLError as e:
            return {"ok": False, "errors": [f"Not valid YAML: {e}"], "services": []}
        if not isinstance(doc, dict) or not isinstance(doc.get("services"), dict) or not doc["services"]:
            return {"ok": False, "errors": ["A compose file needs a top-level 'services' mapping with at least one service"], "services": []}
        services = list(doc["services"].keys())
        errors, warnings = [], []
        for n, s in doc["services"].items():
            if not isinstance(s, dict) or not (s.get("image") or s.get("build")):
                errors.append(f"Service '{n}' needs an 'image' or a 'build'")
            elif s.get("build"):
                warnings.append(f"Service '{n}' uses 'build': the build context must be reachable from the Orca server")
        if not errors and compose_available():  # let compose itself have the final word
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "docker-compose.yml").write_text(yaml_text)
                p = subprocess.run(["docker", "compose", "config", "-q"], cwd=d, capture_output=True, text=True,
                                   timeout=30, env={**os.environ, **self.rt.conn.env()})
                if p.returncode != 0:
                    errors.append(p.stderr.strip() or "docker compose rejected the file")
        elif not errors:
            warnings.append("The docker compose CLI was not found, so only a basic check was done")
        return {"ok": not errors, "errors": errors, "warnings": warnings, "services": services}

    def run(self, job, name, yaml_text, env, action, volumes=False) -> dict:
        if action not in ACTIONS:
            raise ValueError(f"Unknown stack action '{action}'")
        if not compose_available():
            raise RuntimeError("The `docker compose` CLI (v2 plugin) was not found on the machine running Orca")
        proj = project_name(name)
        args = list(ACTIONS[action])
        if action == "down" and volumes:
            args.append("--volumes")
        with tempfile.TemporaryDirectory(prefix="orca-stack-") as d:
            (Path(d) / "docker-compose.yml").write_text(yaml_text)
            if env:
                (Path(d) / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
            cmd = ["docker", "compose", "-p", proj, "--ansi", "never", *args]
            job.emit({"type": "log", "text": "$ " + " ".join(cmd) + "\n"})
            proc = subprocess.Popen(cmd, cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    env={**os.environ, **self.rt.conn.env()}, bufsize=1)
            assert proc.stdout
            for line in proc.stdout:
                job.emit({"type": "log", "text": line})
            code = proc.wait()
        if code != 0:
            raise RuntimeError(f"docker compose {args[0]} exited with code {code}")
        return {"stack": proj, "action": action}

    def list_deployed(self) -> list[dict]:
        stacks: dict[str, dict] = {}
        for c in self.rt.containers.list(all=True):
            if not c["stack"]:
                continue
            s = stacks.setdefault(c["stack"], {"name": c["stack"], "services": {}})
            svc = s["services"].setdefault(c["service"] or "?", {"name": c["service"] or "?", "containers": []})
            svc["containers"].append({"id": c["id"], "name": c["name"], "state": c["state"], "status": c["status"]})
        out = []
        for s in stacks.values():
            services = []
            for svc in s["services"].values():
                running = sum(1 for c in svc["containers"] if c["state"] == "running")
                services.append({**svc, "running": running, "total": len(svc["containers"])})
            total = sum(x["total"] for x in services)
            running = sum(x["running"] for x in services)
            state = "running" if running == total else "stopped" if running == 0 else "partial"
            out.append({"name": s["name"], "state": state, "services": sorted(services, key=lambda x: x["name"])})
        return sorted(out, key=lambda x: x["name"])
