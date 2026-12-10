"""Runs the Orca Docker panel (orca_panel/) as a child process, on demand.

Orcastrator itself stays standard-library only. The panel needs a few packages, so they
are installed into a private virtualenv (~/.orcastrator/orca-venv) the first time you open
the Orca page, and only when you press the button. The panel is started when you open the
page and stopped with the Stop button or when Orcastrator exits.
"""
import atexit
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

PANEL_DIR = Path(__file__).resolve().parent.parent / "orca_panel"
FIRST_PORT = 8421


def _free_port(start=FIRST_PORT):
    for p in range(start, start + 40):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("no free port found for Orca")


class Panel:
    def __init__(self, data_dir):
        self.root = Path(data_dir).expanduser()
        self.venv = self.root / "orca-venv"
        self.proc = None
        self.port = None
        self.token = None
        self.state = "idle"        # idle | installing | starting | error
        self.error = ""
        self.log = []
        self.lock = threading.Lock()
        atexit.register(self.stop)

    # ---- environment
    def python(self):
        return self.venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def ready(self):
        py = self.python()
        if not py.exists():
            return False
        r = subprocess.run([str(py), "-c", "import fastapi, uvicorn, docker, sqlmodel, yaml, multipart, paramiko"],
                           capture_output=True, timeout=60)
        return r.returncode == 0

    def available(self):
        return (PANEL_DIR / "orca" / "main.py").is_file() and (PANEL_DIR / "orca" / "static" / "index.html").is_file()

    # ---- status
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def healthy(self):
        if not self.alive() or not self.port:
            return False
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=1.5) as r:
                return json.load(r).get("name") == "orca"
        except Exception:  # noqa: BLE001
            return False

    def status(self):
        if not self.available():
            return {"state": "missing", "error": "The orca_panel folder is missing or incomplete."}
        if self.state == "installing":
            return {"state": "installing", "log": self.log[-12:]}
        if self.alive():
            if self.healthy():
                return {"state": "running", "url": f"http://127.0.0.1:{self.port}/?token={self.token}", "port": self.port}
            return {"state": "starting", "log": self.log[-12:]}
        if self.state == "error":
            return {"state": "error", "error": self.error, "log": self.log[-20:]}
        try:
            ok = self.ready()
        except Exception:  # noqa: BLE001
            ok = False
        return {"state": "stopped" if ok else "needs_setup", "python": sys.version.split()[0],
                "supported": sys.version_info >= (3, 10)}

    # ---- actions
    def _run(self, cmd):
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            self.log.append(line.rstrip())
            self.log = self.log[-200:]
        return p.wait()

    def install(self):
        with self.lock:
            if self.state == "installing":
                return
            if sys.version_info < (3, 10):
                raise RuntimeError("Orca needs Python 3.10 or newer to run its panel.")
            self.state, self.error, self.log = "installing", "", []

        def work():
            try:
                if not self.python().exists():
                    self.root.mkdir(parents=True, exist_ok=True)
                    if self._run([sys.executable, "-m", "venv", str(self.venv)]) != 0:
                        raise RuntimeError("Could not create a virtualenv. On Debian/Ubuntu install python3-venv.")
                if self._run([str(self.python()), "-m", "pip", "install", "-r", str(PANEL_DIR / "requirements.txt")]) != 0:
                    raise RuntimeError("pip install failed. See the log below.")
                self.state = "idle"
            except Exception as e:  # noqa: BLE001
                self.state, self.error = "error", str(e)

        threading.Thread(target=work, daemon=True).start()

    def start(self):
        with self.lock:
            if self.alive():
                return
            if not self.ready():
                raise RuntimeError("Orca's packages are not installed yet.")
            self.port, self.token = _free_port(), secrets.token_urlsafe(24)
            self.state, self.error, self.log = "idle", "", []
            env = {**os.environ, "ORCA_HOST": "127.0.0.1", "ORCA_PORT": str(self.port), "ORCA_TOKEN": self.token,
                   "ORCA_DATA_DIR": str(self.root / "orca"), "PYTHONPATH": str(PANEL_DIR), "PYTHONUNBUFFERED": "1"}
            self.proc = subprocess.Popen([str(self.python()), "-m", "orca.main"], cwd=str(PANEL_DIR), env=env,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

            def pump(p):
                for line in p.stdout:
                    self.log.append(line.rstrip())
                    self.log = self.log[-200:]
                if p.wait() != 0 and self.proc is p:
                    self.state, self.error = "error", "Orca stopped unexpectedly."

            threading.Thread(target=pump, args=(self.proc,), daemon=True).start()

    def stop(self):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        if self.state == "error":
            self.state = "idle"
