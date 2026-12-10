"""Local HTTP server: JSON API plus static files. Binds to loopback only and requires a
per-run token header on every API call, so a web page you happen to visit cannot drive
terraform on your machine."""
import io
import json
import mimetypes
import re
import secrets
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, loom, providers
from .clone import duplicate
from .model import Store, empty_graph
from .panel import Panel
from .reconcile import import_new, reconcile
from .runner import Runner, check_credentials, tool_versions
from .servers import Servers
from .templates import TEMPLATES, build

STATIC = Path(__file__).resolve().parent.parent / "static"
# Page addresses the browser may open directly (all answered with the same single page; router.js shows the right view)
PAGE = re.compile(r"/(?:aws|azure|gcp|orca|loom|servers)(?:/[A-Za-z0-9][A-Za-z0-9._-]*){0,3}/?")
MAX_BODY = 8 * 1024 * 1024
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


class App:
    def __init__(self, data_dir, extra_hosts=()):
        self.store = Store(Path(data_dir).expanduser() / "projects")
        self.runner = Runner(self.store, providers)
        self.token = secrets.token_urlsafe(24)
        self.hosts = LOCAL_HOSTS | set(extra_hosts)
        self.panel = Panel(data_dir)
        self.servers = Servers(self.store, self.runner, data_dir, self.panel)

    def analyze(self, graph):
        prov = providers.get(graph["settings"].get("provider", "aws"))
        try:
            plain = providers.strip_visual(graph)
            gen = prov.generate(plain)
            issues = prov.validate(plain)
        except Exception as e:  # noqa: BLE001
            return {"hcl": "", "hash": "", "blocks": {}, "addr_map": {}, "issues": [], "errors": 0, "warnings": 0,
                    "gen_error": f"{type(e).__name__}: {e}"}
        gen["issues"] = issues
        gen["errors"] = sum(1 for i in issues if i["sev"] == "error")
        gen["warnings"] = sum(1 for i in issues if i["sev"] == "warn")
        return gen

    def clean(self, graph, pid):
        g = empty_graph(graph.get("project", {}).get("name", pid), pid, (graph.get("settings") or {}).get("provider", "aws"))
        g["project"] = {"id": pid, "name": str(graph.get("project", {}).get("name", pid))[:80]}
        g["settings"].update({k: v for k, v in (graph.get("settings") or {}).items() if isinstance(k, str)})
        for n in graph.get("nodes", []):
            n.setdefault("attrs", {})
            n.setdefault("extra", [])
            g["nodes"].append(n)
        g["edges"] = [e for e in graph.get("edges", []) if {"from", "to", "port"} <= set(e)]
        g["raw_blocks"] = graph.get("raw_blocks", [])
        ids = {n["id"] for n in g["nodes"]}
        g["nolink"] = [x for x in graph.get("nolink", []) if isinstance(x, dict) and {"from", "to", "port"} <= set(x)
                       and x["from"] in ids and x["to"] in ids]
        return g


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        server_version = f"Orcastrator/{__version__}"

        def log_message(self, *a):
            pass

        # ---- plumbing
        def send_json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def err(self, code, msg):
            self.send_json({"error": msg}, code)

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("body too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def host_ok(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").startswith("[") \
                else (self.headers.get("Host") or "").split("]")[0] + "]"
            return host in app.hosts

        def dispatch(self, method):
            u = urlparse(self.path)
            path, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self.host_ok():
                return self.err(403, "bad host")
            if not path.startswith("/api/"):
                return self.static(path) if method == "GET" else self.err(405, "method not allowed")
            if self.headers.get("X-Orca-Token") != app.token:
                return self.err(403, "missing or wrong token")
            try:
                body = self.body() if method in ("POST", "PUT") else {}
                for pat, m, fn in ROUTES:
                    mt = re.fullmatch(pat, path)
                    if mt and m == method:
                        return fn(self, q, body, *mt.groups())
                self.err(404, "no such endpoint")
            except KeyError as e:
                self.err(404, f"not found: {e}")
            except (ValueError, TypeError) as e:
                self.err(400, str(e))
            except RuntimeError as e:
                self.err(409, str(e))

        do_GET = lambda self: self.dispatch("GET")        # noqa: E731
        do_POST = lambda self: self.dispatch("POST")      # noqa: E731
        do_PUT = lambda self: self.dispatch("PUT")        # noqa: E731
        do_DELETE = lambda self: self.dispatch("DELETE")  # noqa: E731

        def static(self, path):
            rel = "index.html" if path in ("/", "") or PAGE.fullmatch(path) else path[len("/static/"):] if path.startswith("/static/") else None
            if rel is None:
                return self.err(404, "not found")
            f = (STATIC / rel).resolve()
            if STATIC.resolve() not in f.parents and f != STATIC.resolve() or not f.is_file():
                return self.err(404, "not found")
            data = f.read_bytes()
            if rel == "index.html":
                data = data.replace(b"__ORCA_TOKEN__", app.token.encode())
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("javascript") else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def send_file(self, name, data, ctype):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    # ---- handlers --------------------------------------------------
    def state(h, q, b):
        return h.send_json({"version": __version__, "providers": providers.all_schemas(), "env": tool_versions(),
                            "projects": app.store.list(), "templates": TEMPLATES})

    def create_project(h, q, b):
        name = (b.get("name") or "untitled").strip()[:80] or "untitled"
        prov = b.get("provider", "aws")
        if prov not in providers.REGISTRY:
            raise ValueError("unknown provider")
        g = app.store.create(name, build(b.get("template", "blank"), name, prov))
        g["gen_hash"] = app.analyze(g)["hash"]
        app.store.save(g)
        h.send_json({"graph": g, "analysis": app.analyze(g), "run": {}})

    def get_project(h, q, b, pid):
        g = app.store.load(pid)
        job = app.runner.latest(pid)
        h.send_json({"graph": g, "analysis": app.analyze(g), "run": app.runner.plan_state(pid),
                     "job": job.view(0) if job else None})

    def put_project(h, q, b, pid):
        g = app.clean(b, pid)
        patch = app.servers.ensure_keys(g)          # "Create a new SSH key pair": make it, keep the public half in the node
        a = app.analyze(g)
        g["gen_hash"] = a["hash"]
        app.store.save(g)
        h.send_json({"analysis": a, "patch": patch})

    def del_project(h, q, b, pid):
        app.store.delete(pid)
        h.send_json({"ok": True})

    def analyze_only(h, q, b, pid):
        h.send_json({"analysis": app.analyze(app.clean(b, pid))})

    def do_import(h, q, b, pid):
        g = app.clean(b["graph"], pid)
        text = b.get("text", "")
        r = import_new(g, text) if b.get("mode", "replace") == "replace" else reconcile(g, text, merge=True)
        h.send_json(r)

    def do_reconcile(h, q, b, pid):
        g = app.clean(b["graph"], pid)
        text = b["text"]
        if b.get("scope") == "node":
            gen = app.analyze(g)
            old = gen["blocks"].get(b["node_id"])
            if not old or old not in gen["hcl"]:
                raise ValueError("Could not locate this resource's code in the generated file. Edit the full file instead.")
            text = gen["hcl"].replace(old, b["text"].strip("\n"), 1)
        h.send_json(reconcile(g, text, b.get("base_hash"), b.get("resolutions"), merge=False))

    def do_duplicate(h, q, b, pid):
        g = app.clean(b["graph"], pid)
        out, created, warnings = duplicate(g, b["node_id"], b.get("suffix", "copy"), b.get("cidr") or None)
        h.send_json({"graph": out, "created": created, "warnings": warnings})

    def do_layout(h, q, b, pid):
        from .layout import autolayout
        g = app.clean(b["graph"], pid)
        for n in g["nodes"]:
            n.pop("x", None); n.pop("y", None)
        autolayout(g)
        h.send_json({"graph": g})

    def do_run(h, q, b, pid):
        g = app.clean(b["graph"], pid)
        action = b.get("action")
        if action not in ("init", "validate", "plan", "apply", "destroy"):
            raise ValueError("unknown action")
        a = app.analyze(g)
        if action in ("plan", "apply") and a["errors"]:
            raise RuntimeError(f"{a['errors']} blocking issue(s) in the diagram. Fix the red nodes first.")
        if action == "destroy" and b.get("confirm") != pid:
            raise RuntimeError("Type the project id to confirm destroy.")
        g["gen_hash"] = a["hash"]
        app.store.save(g)
        job = app.runner.start(g, action)
        h.send_json({"job": job.view(0)})

    def get_job(h, q, b, pid):
        job = app.runner.latest(pid)
        h.send_json({"job": job.view(int(q.get("since", 0))) if job else None, "run": app.runner.plan_state(pid)})

    def runs(h, q, b, pid):
        if q.get("id"):
            return h.send_json({"run": app.runner.run_log(pid, q["id"])})
        h.send_json({"runs": app.runner.history(pid)})

    def versions(h, q, b, pid):
        h.send_json({"versions": app.store.versions(pid)})

    def snapshot(h, q, b, pid):
        g = app.clean(b["graph"], pid)
        h.send_json({"version": app.store.snapshot(g, (b.get("label") or "")[:80])})

    def restore(h, q, b, pid):
        g = app.store.restore(pid, b["version"])
        app.store.save(g)
        h.send_json({"graph": g, "analysis": app.analyze(g)})

    def export(h, q, b, pid):
        g = app.store.load(pid)
        a = app.analyze(g)
        kind = q.get("kind", "tf")
        if kind == "tf":
            return h.send_file("main.tf", a["hcl"].encode(), "text/plain")
        if kind == "json":
            return h.send_file(f"{pid}.orca.json", json.dumps(g, indent=1).encode(), "application/json")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("main.tf", a["hcl"])
            z.writestr(f"{pid}.orca.json", json.dumps(g, indent=1))
        h.send_file(f"{pid}.zip", buf.getvalue(), "application/zip")

    def aws_check(h, q, b):
        h.send_json(check_credentials(b.get("profile", ""), b.get("region", "us-east-1")))

    def panel_status(h, q, b):
        h.send_json(app.panel.status())

    def panel_install(h, q, b):
        app.panel.install()
        h.send_json(app.panel.status())

    def panel_start(h, q, b):
        app.panel.start()
        h.send_json(app.panel.status())

    def panel_stop(h, q, b):
        app.panel.stop()
        h.send_json(app.panel.status())

    def srv_list(h, q, b):
        h.send_json({"servers": app.servers.list()})

    def srv_get(h, q, b, pid, name):
        h.send_json({"server": app.servers.get(pid, name)})

    def srv_settings(h, q, b, pid, name):
        app.servers.set_settings(pid, name, b)
        h.send_json({"server": app.servers.get(pid, name)})

    def srv_check(h, q, b, pid, name):
        h.send_json(app.servers.check(pid, name))

    def srv_install(h, q, b, pid, name):
        h.send_json({"job": app.servers.install_docker(pid, name).view(0)})

    def srv_run(h, q, b, pid, name):
        h.send_json({"job": app.servers.run(pid, name, b.get("cmd")).view(0)})

    def srv_orca(h, q, b, pid, name):
        h.send_json(app.servers.add_to_orca(pid, name))

    def srv_key(h, q, b, pid, name):
        fname, data = app.servers.key_file(pid, name)
        h.send_file(fname, data, "application/x-pem-file")

    def srv_key_upload(h, q, b, pid, name):
        h.send_json({"server": app.servers.upload_key(pid, name, b.get("filename"), b.get("content"))})

    def srv_key_forget(h, q, b, pid, name):
        h.send_json({"server": app.servers.forget_key(pid, name)})

    def srv_job(h, q, b):
        h.send_json({"job": app.servers.job(q.get("id", ""), int(q.get("since", 0)))})

    def srv_job_stop(h, q, b):
        h.send_json({"job": app.servers.stop_job(b.get("id", ""))})

    def loom_route(fn):
        def go(h, q, b):
            try:
                out = fn(b)
            except OSError as e:  # a vanished file, no permission...: show it in the page, don't crash the thread
                raise ValueError(e.strerror or str(e))
            h.send_json(out)
        return go

    P = r"/api/project/([a-z0-9][a-z0-9\-]*)"
    SP = r"/api/servers/([a-z0-9][a-z0-9\-]*)/([a-z0-9][a-z0-9_\-]*)"
    ROUTES = [
        (r"/api/state", "GET", state),
        (r"/api/projects", "POST", create_project),
        (P, "GET", get_project), (P, "PUT", put_project), (P, "DELETE", del_project),
        (P + "/analyze", "POST", analyze_only),
        (P + "/import", "POST", do_import),
        (P + "/reconcile", "POST", do_reconcile),
        (P + "/duplicate", "POST", do_duplicate),
        (P + "/layout", "POST", do_layout),
        (P + "/run", "POST", do_run),
        (P + "/job", "GET", get_job),
        (P + "/runs", "GET", runs),
        (P + "/versions", "GET", versions), (P + "/versions", "POST", snapshot),
        (P + "/restore", "POST", restore),
        (P + "/export", "GET", export),
        (r"/api/aws/check", "POST", aws_check),
        (r"/api/panel", "GET", panel_status), (r"/api/panel/install", "POST", panel_install),
        (r"/api/panel/start", "POST", panel_start), (r"/api/panel/stop", "POST", panel_stop),
        (r"/api/servers", "GET", srv_list), (r"/api/servers/job", "GET", srv_job), (r"/api/servers/job/stop", "POST", srv_job_stop),
        (SP, "GET", srv_get), (SP + "/settings", "POST", srv_settings), (SP + "/check", "POST", srv_check),
        (SP + "/install-docker", "POST", srv_install), (SP + "/run", "POST", srv_run), (SP + "/orca", "POST", srv_orca),
        (SP + "/key", "GET", srv_key), (SP + "/key-upload", "POST", srv_key_upload), (SP + "/key-forget", "POST", srv_key_forget),
        *[(f"/api/loom/{name}", "POST", loom_route(fn)) for name, fn in loom.HANDLERS.items()],
    ]
    return H


def serve(host, port, data_dir, extra_hosts=()):
    app = App(data_dir, extra_hosts)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    return httpd, app
