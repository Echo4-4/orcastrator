"""Servers: the EC2 instances in your AWS projects, reachable over SSH. Standard library only.

A server is an aws_instance node of a project. Once Terraform has applied it, its address comes from the project's
terraform.tfstate. Everything that touches the machine goes through the system `ssh` program (your keys, your
known_hosts rules), so no SSH library is needed:

    check            can we log in, is Docker installed, may this user run it
    install_docker   installs and starts Docker (dnf, apt or yum) and lets the login user run it
    run              any command, with live output (the console on the Servers page)
    add_to_orca      saves the server as an SSH host in the Orca Docker panel

Per-server choices (login user, key file, address override) live in ~/.orcastrator/servers.json.
A key you type a path for is only passed to ssh by path; it is never read or copied. A key you choose with the file picker\nhas to be uploaded, so Orcastrator keeps one private copy in <data dir>/keys (folder 700, file 600) until you remove it.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .providers.aws import keypair_name

USER_RE = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-]{0,252}")
NODE_RE = re.compile(r"[a-z0-9][a-z0-9_\-]*")
MAX_CMD = 4000
RUN_TIMEOUT = 900

INSTALL_SCRIPT = r"""set -e
echo "== Installing Docker on $(. /etc/os-release 2>/dev/null; echo ${PRETTY_NAME:-this server})"
if command -v docker >/dev/null 2>&1; then echo "Docker is already installed: $(docker --version)"; else
  if command -v dnf >/dev/null 2>&1; then sudo dnf install -y docker
  elif command -v apt-get >/dev/null 2>&1; then sudo apt-get update -y && sudo apt-get install -y docker.io
  elif command -v yum >/dev/null 2>&1; then sudo yum install -y docker
  else echo "No supported package manager (dnf, apt-get, yum) found."; exit 3; fi
fi
sudo systemctl enable --now docker
sudo usermod -aG docker "$(id -un)"
echo "== Done: $(sudo docker --version)"
echo "The login user was added to the docker group; the next connection can run docker without sudo."
"""

CHECK_SCRIPT = (
    "echo orca-ok;"
    "if command -v docker >/dev/null 2>&1; then echo \"docker:$(docker --version 2>/dev/null | head -n1)\"; else echo docker:none; fi;"
    "if id -nG | tr ' ' '\\n' | grep -qx docker; then echo group:yes; else echo group:no; fi;"
    "if sudo -n true 2>/dev/null; then echo sudo:yes; else echo sudo:no; fi"
)


class SshJob:
    """Output of one remote command, polled by the browser."""

    def __init__(self, label):
        self.id = f"j{int(time.time() * 1000)}{os.urandom(2).hex()}"
        self.label, self.status, self.lines, self.lock = label, "running", [], threading.Lock()
        self.started, self.ended, self.proc = time.time(), None, None

    def emit(self, text, stream="out"):
        with self.lock:
            self.lines.append({"i": len(self.lines), "s": stream, "x": text})

    def view(self, since=0):
        with self.lock:
            return {"id": self.id, "label": self.label, "status": self.status, "lines": self.lines[since:],
                    "total": len(self.lines), "ended": self.ended}


class Servers:
    def __init__(self, store, runner, data_dir, panel):
        self.store, self.runner, self.panel = store, runner, panel
        self.root = Path(data_dir).expanduser()
        self.file = self.root / "servers.json"
        self.known_hosts = self.root / "known_hosts"
        self.jobs = {}
        self.lock = threading.Lock()

    # ---- saved choices -------------------------------------------------------------------------------
    def _all(self):
        try:
            return json.loads(self.file.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, data):
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, self.file)

    def settings(self, pid, name):
        s = self._all().get(f"{pid}/{name}", {})
        return {"user": s.get("user") or "ec2-user", "key": s.get("key") or "", "host": s.get("host") or ""}

    def set_settings(self, pid, name, body):
        self.node(pid, name)
        user = str(body.get("user") or "ec2-user").strip()
        key = str(body.get("key") or "").strip()
        host = str(body.get("host") or "").strip()
        if not USER_RE.fullmatch(user):
            raise ValueError("The login user may only use lowercase letters, digits, _ and -.")
        if host and not HOST_RE.fullmatch(host):
            raise ValueError("The address override must be an IP address or host name.")
        if key:
            kp = Path(key).expanduser()
            if not kp.is_absolute() or not kp.is_file():
                raise ValueError("Key file not found. Give the full path to the .pem file on this computer.")
            key = str(kp)
        with self.lock:
            data = self._all()
            data[f"{pid}/{name}"] = {"user": user, "key": key, "host": host}
            self._save(data)
        return self.settings(pid, name)

    # ---- discovery -----------------------------------------------------------------------------------
    def node(self, pid, name):
        if not NODE_RE.fullmatch(name or ""):
            raise KeyError("bad server name")
        if not self.store.exists(pid):
            raise KeyError("project not found")
        g = self.store.load(pid)
        for n in g["nodes"]:
            if n["type"] == "aws_instance" and n["name"] == name:
                return n
        raise KeyError("server not found")

    def _state_instances(self, pid):
        """name -> attributes of every aws_instance in the project's Terraform state."""
        f = self.runner.workdir(pid) / "terraform.tfstate"
        try:
            st = json.loads(f.read_text())
        except (OSError, ValueError):
            return {}
        out = {}
        for r in st.get("resources", []):
            if r.get("type") == "aws_instance" and r.get("mode") == "managed":
                insts = r.get("instances") or []
                if insts:
                    out[r["name"]] = insts[0].get("attributes") or {}
        return out

    # ---- key pairs made by Orcastrator ----------------------------------------------------------------
    def key_path(self, kn):
        return self.root / "keys" / f"{kn}.pem"

    def ensure_keys(self, graph):
        """For every instance with "Create a new SSH key pair" on and no public key yet, make the pair with ssh-keygen
        (private key stays in <data dir>/keys, mode 600) and put the PUBLIC key into the node. Returns {node id: attrs}
        so the browser can show what was filled in."""
        patch = {}
        pid = graph["project"]["id"]
        for n in graph.get("nodes", []):
            at = n.get("attrs", {})
            if n.get("type") != "aws_instance" or not at.get("new_key") or str(at.get("public_key") or "").strip():
                continue
            kn = keypair_name(pid, n["name"])
            priv = self.key_path(kn)
            pub = priv.with_name(priv.name + ".pub")
            if not (priv.is_file() and pub.is_file()):
                if not shutil.which("ssh-keygen"):
                    raise ValueError("ssh-keygen was not found, so a key pair cannot be made. Install OpenSSH, or paste your own public key.")
                priv.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.chmod(priv.parent, 0o700)
                except OSError:
                    pass
                for f in (priv, pub):
                    f.unlink(missing_ok=True)
                r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"orcastrator {kn}", "-f", str(priv)],
                                   capture_output=True, text=True, timeout=30)
                if r.returncode != 0 or not pub.is_file():
                    raise ValueError("ssh-keygen failed: " + ((r.stderr or r.stdout).strip().splitlines() or ["unknown error"])[-1])
            at["public_key"] = " ".join(pub.read_text().split())
            patch[n["id"]] = {"public_key": at["public_key"]}
        return patch

    def key_file(self, pid, name):
        """(download name, bytes) of the key Orcastrator made for this server."""
        n = self.node(pid, name)
        kn = keypair_name(pid, name)
        f = self.key_path(kn)
        if not n["attrs"].get("new_key") or not f.is_file():
            raise KeyError("no key was made for this server")
        return f.name, f.read_bytes()

    MAX_KEY = 64 * 1024

    def upload_key(self, pid, name, filename, content):
        """Keep a private key picked in the browser: <data dir>/keys/uploaded-<pid>-<name>.pem, mode 600, then use it."""
        self.node(pid, name)
        text = str(content or "").replace("\r\n", "\n").strip()
        if not text:
            raise ValueError("That file is empty.")
        if len(text) > self.MAX_KEY:
            raise ValueError("That file is too big to be a key.")
        head = text.splitlines()[0]
        if re.match(r"^(ssh-(rsa|ed25519|dss)|ecdsa-sha2-\S+) ", text) or "PUBLIC KEY" in head:
            raise ValueError("That is a public key. Choose the private key (the .pem file you downloaded from AWS).")
        if not (head.startswith("-----BEGIN") and "PRIVATE KEY-----" in head) or "-----END" not in text:
            raise ValueError("That does not look like a private key. It should start with -----BEGIN ... PRIVATE KEY-----.")
        if "ENCRYPTED" in head or "Proc-Type: 4,ENCRYPTED" in text:
            raise ValueError("That key is protected by a passphrase, and ssh cannot ask for it here. Remove the passphrase or use ssh-agent.")
        dest = self.root / "keys" / f"uploaded-{pid}-{name}.pem"
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(dest.parent, 0o700)
        except OSError:
            pass
        tmp = dest.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text + "\n")
        os.replace(tmp, dest)
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass
        cur = self.settings(pid, name)
        self.set_settings(pid, name, {"user": cur["user"], "key": str(dest), "host": cur["host"]})
        return self.get(pid, name)

    def forget_key(self, pid, name):
        """Delete the copy made by upload_key and clear the saved key path."""
        self.node(pid, name)
        dest = self.root / "keys" / f"uploaded-{pid}-{name}.pem"
        dest.unlink(missing_ok=True)
        cur = self.settings(pid, name)
        with self.lock:
            data = self._all()
            data[f"{pid}/{name}"] = {"user": cur["user"], "key": "", "host": cur["host"]}
            self._save(data)
        return self.get(pid, name)

    def _guess_key(self, key_name):
        if not key_name:
            return ""
        for d in (self.root / "keys", Path.home() / ".ssh"):
            for ext in (".pem", ""):
                p = d / (key_name + ext)
                if p.is_file():
                    return str(p)
        return ""

    def describe(self, pid, node, state):
        name = node["name"]
        at = state.get(name) or {}
        st = self.settings(pid, name)
        made = bool(node["attrs"].get("new_key")) and self.key_path(keypair_name(pid, name)).is_file()
        key_name = keypair_name(pid, name) if made else (node["attrs"].get("key_name") or at.get("key_name") or "")
        ip = st["host"] or at.get("public_ip") or ""
        return {
            "id": f"{pid}/{name}", "pid": pid, "name": name,
            "instance_type": node["attrs"].get("instance_type") or "",
            "key_name": key_name,
            "wants_docker": bool(node["attrs"].get("install_docker")), "key_made": made,
            "applied": bool(at.get("id")), "instance_id": at.get("id") or "",
            "state": at.get("instance_state") or ("" if not at.get("id") else "unknown"),
            "ip": ip, "public_dns": at.get("public_dns") or "", "private_ip": at.get("private_ip") or "",
            "user": st["user"], "key": st["key"] or self._guess_key(key_name), "host_override": st["host"],
            "can_connect": bool(ip),
            "key_uploaded": bool(st["key"]) and Path(st["key"]) == self.root / "keys" / f"uploaded-{pid}-{name}.pem",
        }

    def list(self):
        out = []
        for p in self.store.list():
            if p["provider"] != "aws":
                continue
            try:
                g = self.store.load(p["id"])
            except (OSError, ValueError, KeyError):
                continue
            state = self._state_instances(p["id"])
            for n in g["nodes"]:
                if n["type"] == "aws_instance":
                    d = self.describe(p["id"], n, state)
                    d["project"] = p["name"]
                    out.append(d)
        return out

    def get(self, pid, name):
        n = self.node(pid, name)
        d = self.describe(pid, n, self._state_instances(pid))
        d["project"] = self.store.load(pid)["project"]["name"]
        return d

    # ---- ssh -----------------------------------------------------------------------------------------
    def _target(self, pid, name):
        d = self.get(pid, name)
        if not d["ip"]:
            raise RuntimeError("This server has no public address yet. Apply the project (and give the instance a public IP), "
                               "or type an address in the settings.")
        if not HOST_RE.fullmatch(d["ip"]) or not USER_RE.fullmatch(d["user"]):
            raise RuntimeError("The server address or login user looks wrong. Check the settings.")
        return d

    def _ssh_cmd(self, d):
        if not shutil.which("ssh"):
            raise RuntimeError("The `ssh` program was not found. Install OpenSSH (it is built into Windows 10+, macOS and most Linux).")
        self.root.mkdir(parents=True, exist_ok=True)
        a = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self.known_hosts}",
             "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "LogLevel=ERROR"]
        if d["key"]:
            a += ["-i", d["key"], "-o", "IdentitiesOnly=yes"]
        return a + [f"{d['user']}@{d['ip']}"]

    @staticmethod
    def _nice_error(text):
        t = (text or "").strip()
        low = t.lower()
        if "permission denied" in low:
            return "The server refused the login (wrong user or key). Amazon Linux uses ec2-user, Ubuntu uses ubuntu."
        if "timed out" in low or "connection refused" in low or "no route" in low:
            return "Could not reach the server on port 22. Check that the instance is running, has a public IP, and its security group allows SSH from your address."
        if "identity file" in low and "not accessible" in low:
            return "The key file could not be read. Check the path in the settings."
        if "unprotected private key" in low or "bad permissions" in low:
            return "The key file is too open. Run: chmod 600 <your key file>"
        return t.splitlines()[-1] if t else "Could not connect."

    def check(self, pid, name):
        d = self._target(pid, name)
        try:
            r = subprocess.run(self._ssh_cmd(d) + [CHECK_SCRIPT], capture_output=True, text=True, timeout=40)
        except subprocess.TimeoutExpired:
            return {"reachable": False, "error": "Timed out talking to the server."}
        if r.returncode != 0 or "orca-ok" not in r.stdout:
            return {"reachable": False, "error": self._nice_error(r.stderr or r.stdout)}
        kv = dict(l.split(":", 1) for l in r.stdout.splitlines() if ":" in l)
        docker = kv.get("docker", "none").strip()
        return {"reachable": True, "docker": None if docker == "none" else docker,
                "docker_group": kv.get("group") == "yes", "sudo": kv.get("sudo") == "yes", "error": ""}

    def _start(self, label, argv, stdin=None):
        job = SshJob(label)
        with self.lock:
            for k in [k for k, j in self.jobs.items() if j.status != "running" and time.time() - (j.ended or 0) > 3600]:
                del self.jobs[k]
            self.jobs[job.id] = job

        def work():
            try:
                job.emit("$ " + label, "cmd")
                p = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                job.proc = p
                timer = threading.Timer(RUN_TIMEOUT, p.kill)
                timer.start()
                if stdin is not None:
                    try:
                        p.stdin.write(stdin)
                        p.stdin.close()
                    except OSError:
                        pass
                for line in p.stdout:
                    job.emit(line.rstrip("\n"))
                rc = p.wait()
                timer.cancel()
                if rc == 0:
                    job.status = "ok"
                    job.emit(f"exit {rc}", "info")
                else:
                    job.status = "failed"
                    job.emit(self._nice_error("\n".join(l["x"] for l in job.lines[-3:])) if rc == 255 else f"exit {rc}", "err")
            except Exception as e:  # noqa: BLE001 - show anything in the console
                job.status = "failed"
                job.emit(f"Internal error: {e}", "err")
            finally:
                job.ended = time.time()

        threading.Thread(target=work, daemon=True).start()
        return job

    def install_docker(self, pid, name):
        d = self._target(pid, name)
        return self._start("install docker", self._ssh_cmd(d) + ["bash -s"], stdin=INSTALL_SCRIPT)

    def run(self, pid, name, cmd):
        cmd = str(cmd or "").strip()
        if not cmd:
            raise ValueError("Type a command first.")
        if len(cmd) > MAX_CMD:
            raise ValueError("That command is too long.")
        d = self._target(pid, name)
        return self._start(cmd, self._ssh_cmd(d) + [cmd])

    def job(self, jid, since=0):
        j = self.jobs.get(jid)
        if not j:
            raise KeyError("job not found")
        return j.view(since)

    def stop_job(self, jid):
        j = self.jobs.get(jid)
        if not j:
            raise KeyError("job not found")
        if j.proc and j.status == "running":
            j.proc.kill()
        return j.view(0)

    # ---- Orca ----------------------------------------------------------------------------------------
    def _panel(self, method, path, body=None):
        st = self.panel.status()
        if st.get("state") != "running":
            raise RuntimeError("Open the Orca page once so its panel is running, then try again.")
        req = urllib.request.Request(f"http://127.0.0.1:{self.panel.port}/api{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Orca-Token": self.panel.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("detail")
            except Exception:  # noqa: BLE001
                msg = None
            raise RuntimeError(f"Orca said: {msg or e.code}") from None
        except (urllib.error.URLError, OSError) as e:
            raise RuntimeError(f"Could not reach the Orca panel: {e}") from None

    def _trust_host(self, ip):
        """Orca's ssh has no terminal, so it cannot ask "trust this host?" on first contact. Do what answering yes
        would: add the server's host key to ~/.ssh/known_hosts (unless it is already there). Returns a note for the page."""
        manual = f"Run `ssh {ip}` once in a terminal and answer yes, so Orca's ssh trusts this server."
        kh = Path.home() / ".ssh" / "known_hosts"
        try:
            if kh.is_file() and shutil.which("ssh-keygen"):
                f = subprocess.run(["ssh-keygen", "-F", ip, "-f", str(kh)], capture_output=True, text=True, timeout=10)
                if f.stdout.strip():
                    return ""
            if not shutil.which("ssh-keyscan"):
                return manual
            r = subprocess.run(["ssh-keyscan", "-T", "8", "-H", ip], capture_output=True, text=True, timeout=25)
            keys = r.stdout.strip()
            if not keys:
                return "Could not read the server's host key (is port 22 open to you?). " + manual
            kh.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(kh, "a", encoding="utf-8") as fh:
                fh.write(keys + "\n")
            return f"Added the server's host key to ~/.ssh/known_hosts (as answering yes would), so Orca's ssh does not stop to ask."
        except (OSError, subprocess.SubprocessError):
            return manual

    def add_to_orca(self, pid, name):
        d = self._target(pid, name)
        url = f"ssh://{d['user']}@{d['ip']}"
        host = {"name": f"{pid}-{name}", "kind": "ssh", "url": url, "tls_dir": "", "tls_verify": True, "is_default": False}
        existing = next((h for h in self._panel("GET", "/hosts") if h["name"] == host["name"]), None)
        saved = self._panel("PUT", f"/hosts/{existing['id']}", host) if existing else self._panel("POST", "/hosts", host)
        note = ""
        if d["key"] and os.environ.get("SSH_AUTH_SOCK") and shutil.which("ssh-add"):
            r = subprocess.run(["ssh-add", d["key"]], capture_output=True, text=True, timeout=20)
            note = "Key added to your ssh-agent so Orca can use it." if r.returncode == 0 else \
                "Could not add the key to ssh-agent (it may have a passphrase). Run: ssh-add " + d["key"]
        elif d["key"]:
            note = ("Orca connects with your normal ssh setup. Add this to ~/.ssh/config (or run ssh-add):\n"
                    f"Host {d['ip']}\n  User {d['user']}\n  IdentityFile {d['key']}\n  IdentitiesOnly yes")
        trust = self._trust_host(d["ip"])
        note = (note + "\n" if note and trust else note) + trust
        return {"host": saved, "url": url, "note": note,
                "warning": "The address changes if the instance is stopped and started, unless it has an Elastic IP."}
