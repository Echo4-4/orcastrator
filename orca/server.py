"""Local HTTP server: JSON API plus static files. Binds to loopback only and requires a
per-run token header on every API call, so a web page you happen to visit cannot drive
terraform on your machine."""
import io
import json
import mimetypes
import os
import re
import secrets
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, envs, gitops, golden, loom, offline, policy, providers, remote_state, requirements
from .clone import duplicate
from .model import Store, empty_graph, slug
from .panel import Panel
from .reconcile import import_new, reconcile
from .runner import Runner, check_credentials, tf_binary, tool_versions
from .servers import Servers
from .templates import TEMPLATES, build

STATIC = Path(__file__).resolve().parent.parent / "static"
# Page addresses the browser may open directly (all answered with the same single page; router.js shows the right view)
PAGE = re.compile(r"/(?:aws|azure|gcp|orca|loom|servers|requirements|help)(?:/[A-Za-z0-9][A-Za-z0-9._-]*){0,3}/?")
MAX_BODY = 8 * 1024 * 1024
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


class App:
    def __init__(self, data_dir, extra_hosts=()):
        self.data_dir = Path(data_dir).expanduser()
        self.store = Store(self.data_dir / "projects")
        self.runner = Runner(self.store, providers)
        self.token = secrets.token_urlsafe(24)
        self.hosts = LOCAL_HOSTS | set(extra_hosts)
        self.panel = Panel(data_dir)
        self.servers = Servers(self.store, self.runner, data_dir, self.panel)
        loom.use_data_dir(data_dir)

    def analyze(self, graph):
        prov = providers.get(graph["settings"].get("provider", "aws"))
        try:
            plain = providers.strip_visual(graph)
            gen = prov.generate(plain)
            issues = prov.validate(plain)
        except Exception as e:  # noqa: BLE001
            return {"hcl": "", "hash": "", "blocks": {}, "addr_map": {}, "issues": [], "errors": 0, "warnings": 0,
                    "gen_error": f"{type(e).__name__}: {e}"}
        be = (graph.get("settings") or {}).get("backend") or {}
        if be.get("type") == "s3":
            try:
                remote_state.normalize(be, graph["project"]["id"], graph["settings"].get("region"))
            except ValueError as e:
                issues.append({"node": None, "sev": "error", "code": "backend_invalid", "msg": f"Remote state settings: {e}"})
        issues = policy.apply(issues, (graph.get("settings") or {}).get("policy"))
        gen["issues"] = issues
        gen["errors"] = sum(1 for i in issues if i["sev"] == "error")
        gen["warnings"] = sum(1 for i in issues if i["sev"] == "warn")
        return gen

    def clean(self, graph, pid):
        g = empty_graph(graph.get("project", {}).get("name", pid), pid, (graph.get("settings") or {}).get("provider", "aws"))
        g["project"] = {"id": pid, "name": str(graph.get("project", {}).get("name", pid))[:80]}
        g["settings"].update({k: v for k, v in (graph.get("settings") or {}).items() if isinstance(k, str)})
        # The policy and the environments (versions, promotions, approvals) change only through their own routes,
        # which check and record every change, never by saving the diagram.
        try:
            stored = self.store.load(pid)["settings"]
        except (KeyError, OSError, ValueError):
            stored = {}
        for k in ("policy", "environments"):
            g["settings"].pop(k, None)
            if stored.get(k):
                g["settings"][k] = stored[k]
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


MAX_NODES = 5000


def check_graph(g):
    """Refuse a file that is not an Orcastrator diagram before any of it is stored."""
    if not isinstance(g, dict) or not isinstance(g.get("nodes"), list) or not isinstance(g.get("project", {}), dict):
        raise ValueError("That JSON is not an Orcastrator diagram (it has no list of resources).")
    if len(g["nodes"]) > MAX_NODES:
        raise ValueError("That diagram has too many resources.")
    seen = set()
    for n in g["nodes"]:
        if not isinstance(n, dict) or not all(isinstance(n.get(k), str) and n.get(k) for k in ("id", "type", "name")):
            raise ValueError("That diagram has a resource without an id, type and name.")
        if not isinstance(n.get("attrs", {}), dict) or not isinstance(n.get("extra", []), list) or n["id"] in seen:
            raise ValueError("That diagram has a damaged resource entry.")
        seen.add(n["id"])
    for k in ("edges", "raw_blocks", "nolink"):
        if not isinstance(g.get(k, []), list):
            raise ValueError("That diagram is damaged.")
    if not isinstance(g.get("settings", {}), dict):
        raise ValueError("That diagram is damaged.")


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

        def send_path(self, name, path, ctype):
            """Stream a file from disk (the offline zip can be hundreds of MB)."""
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(os.path.getsize(path)))
            self.end_headers()
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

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

    def import_project(h, q, b):
        """Make a NEW project from a file the person chose: an Orcastrator diagram (.orca.json) or Terraform text."""
        kind, text = b.get("kind"), b.get("text")
        name = str(b.get("name") or "").strip()[:80]
        if not isinstance(text, str) or not text.strip():
            raise ValueError("That file is empty.")
        if kind == "orca":
            try:
                src = json.loads(text)
            except ValueError:
                raise ValueError("That file is not valid JSON.")
            check_graph(src)
            prov = (src.get("settings") or {}).get("provider", "aws")
            if prov not in providers.REGISTRY:
                raise ValueError(f"This diagram is for '{prov}', which this version does not know.")
            name = name or str((src.get("project") or {}).get("name") or "imported")[:80]
            g = app.clean(src, slug(name))
            note = ""
        elif kind == "tf":
            prov = b.get("provider", "aws")
            if prov not in providers.REGISTRY:
                raise ValueError("unknown provider")
            name = name or "imported"
            r = import_new(build("blank", name, prov), text)
            if not r.get("ok"):
                at = f" (line {r['line']})" if r.get("line") else ""
                raise ValueError(f"Could not read that Terraform{at}: {r.get('error')}")
            g = r["graph"]
            n_raw = sum(1 for n in g["nodes"] if n.get("type") == "raw")
            note = (f"{len(g['nodes']) - n_raw} resource(s) drawn" + (f", {n_raw} kept as code blocks Orcastrator has no picture for" if n_raw else "")) \
                if g["nodes"] else "No resources were found in that file."
        else:
            raise ValueError("unknown file kind")
        g = app.store.create(name, g)
        g["gen_hash"] = app.analyze(g)["hash"]
        app.store.save(g)
        h.send_json({"graph": g, "analysis": app.analyze(g), "id": g["project"]["id"], "note": note})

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

    def state_get(h, q, b, pid):
        g = app.store.load(pid)
        h.send_json(remote_state.describe(g["settings"], pid, app.runner.workdir(pid), tf_binary()))

    def state_set(h, q, b, pid):
        """Save the State settings (checked here, not only in the page)."""
        g = app.store.load(pid)
        cfg = remote_state.normalize(b.get("backend"), pid, g["settings"].get("region"))
        g["settings"]["backend"] = cfg
        a = app.analyze(g)
        g["gen_hash"] = a["hash"]
        app.store.save(g)
        h.send_json({"settings": g["settings"], "analysis": a,
                     "state": remote_state.describe(g["settings"], pid, app.runner.workdir(pid), tf_binary())})

    def state_migrate(h, q, b, pid):
        g = app.store.load(pid)
        if app.analyze(g)["errors"]:
            raise RuntimeError("Fix the red issues in the diagram first.")
        h.send_json({"job": app.runner.start(g, "migrate").view(0)})

    def state_backup(h, q, b, pid):
        rec = remote_state.backup(app.runner.workdir(pid), "manual")
        if not rec:
            raise ValueError("There is no local state file to back up.")
        h.send_json({"backup": rec})

    def state_bucket_tf(h, q, b, pid):
        g = app.store.load(pid)
        cfg = g["settings"].get("backend") or {}
        if cfg.get("type") != "s3":
            raise ValueError("Choose S3 and save first.")
        h.send_file("state-bucket.tf", remote_state.bucket_terraform(cfg).encode(), "text/plain")

    def env_hcls(g):
        """With environments on: {environment: its generated HCL}, for the repo's envs/<environment>/main.tf."""
        if not envs.enabled(g["settings"]):
            return None
        out = {}
        for e in envs.ENVS:
            a = app.analyze(envs.graph_for(g, e))
            if a["errors"]:
                raise RuntimeError(f"{a['errors']} blocking issue(s) in {e}. Fix them before proposing a change.")
            out[e] = a["hcl"]
        return out

    def git_cfg(g):
        cfg = (g["settings"].get("git") or {})
        if not cfg.get("repo"):
            raise ValueError("Link this project to a GitHub repository first.")
        return cfg

    def git_get(h, q, b, pid):
        g = app.store.load(pid)
        cfg = g["settings"].get("git") or {}
        out = {"config": cfg, "login": loom.core.GH_LOGIN.status(), "proposals": gitops.read_proposals(app.store.dir(pid) / "proposals.json"),
               "remote_state": remote_state.is_s3(g["settings"])}
        if cfg.get("repo"):
            names = list(envs.ENVS) if envs.enabled(g["settings"]) else None
            out["environments"] = names
            out["workflow"] = gitops.workflow(g, cfg, names)
            out["workflow_path"] = ".github/workflows/" + gitops.workflow_name(pid)
            out["roles_tf"] = gitops.aws_roles_terraform(g, cfg, names)
            try:
                gitops.check_clone(cfg)
                out["clone_ok"] = True
            except gitops.GitOpsError as e:
                out["clone_ok"], out["clone_note"] = False, str(e)
            if q.get("live") == "1" and out["login"].get("connected"):
                try:
                    out["status"] = gitops.status(g, cfg, out["proposals"])
                except loom.LoomError as e:
                    out["status_error"] = str(e.detail)
        h.send_json(out)

    def git_set(h, q, b, pid):
        g = app.store.load(pid)
        cfg = gitops.normalize(b.get("git"), pid)
        if cfg and cfg.get("clone"):
            try:
                gitops.check_clone(cfg)
            except gitops.GitOpsError as e:
                raise ValueError(str(e))
        g["settings"]["git"] = cfg
        app.store.save(g)
        h.send_json({"settings": g["settings"]})

    def git_propose(h, q, b, pid):
        g = app.store.load(pid)
        cfg = git_cfg(g)
        a = app.analyze(g)
        if a["errors"]:
            raise RuntimeError(f"{a['errors']} blocking issue(s) in the diagram. Fix them before proposing a change.")
        try:
            rec = gitops.propose(g, a, cfg, app.data_dir / "worktrees", str(b.get("title") or "")[:120], str(b.get("body") or "")[:4000],
                                 envs=env_hcls(g))
        except gitops.GitOpsError as e:
            raise RuntimeError(str(e))
        except loom.LoomError as e:
            raise RuntimeError(f"GitHub refused: {e.detail}")
        gitops.add_proposal(app.store.dir(pid) / "proposals.json", rec)
        h.send_json({"proposal": rec})

    def git_roles_tf(h, q, b, pid):
        g = app.store.load(pid)
        names = list(envs.ENVS) if envs.enabled(g["settings"]) else None
        h.send_file("orcastrator-github-oidc.tf", gitops.aws_roles_terraform(g, git_cfg(g), names).encode(), "text/plain")

    def git_workflow(h, q, b, pid):
        g = app.store.load(pid)
        names = list(envs.ENVS) if envs.enabled(g["settings"]) else None
        h.send_file(gitops.workflow_name(pid), gitops.workflow(g, git_cfg(g), names).encode(), "text/plain")

    def who():
        """Who made a policy change. Local mode: the GitHub login if there is one, else the computer's user."""
        st = loom.core.GH_LOGIN.status()
        if st.get("connected") and st.get("login"):
            return st["login"]
        try:
            import getpass
            return getpass.getuser()
        except Exception:  # noqa: BLE001
            return "local user"

    def policy_view(g):
        pid, pol = g["project"]["id"], g["settings"].get("policy") or {}
        a = app.analyze(g)
        plan = app.runner.plan_state(pid).get("plan") or {}
        return {"rules": [{"code": k, "title": t, "group": grp, "default": policy.DEFAULTS.get(k, "warn")} for k, (t, grp) in policy.RULES.items()],
                "levels": policy.levels(pol), "scanners": policy.scanner_levels(pol), "scanners_installed": policy.scanner_info(),
                "overrides": policy.overrides(pol), "log": policy.read_log(app.store.dir(pid) / "policy-log.jsonl", 100),
                "findings": [i for i in a["issues"] if i.get("policy")], "errors": a["errors"],
                "plan_policy": plan.get("policy"), "nodes": {n["id"]: (n.get("attrs") or {}).get("name") or n["id"] for n in g["nodes"]}}

    def policy_get(h, q, b, pid):
        h.send_json(policy_view(app.store.load(pid)))

    def policy_set(h, q, b, pid):
        g = app.store.load(pid)
        lv, sc = policy.normalize_levels(b)
        pol = dict(g["settings"].get("policy") or {})
        before = (policy.levels(pol), policy.scanner_levels(pol))
        pol["levels"], pol["scanners"] = lv, sc
        after = (policy.levels(pol), policy.scanner_levels(pol))
        changed = {k: [before[0][k], v] for k, v in after[0].items() if before[0][k] != v}
        changed.update({k: [before[1][k], v] for k, v in after[1].items() if before[1][k] != v})
        if changed:
            weaker = [k for k, (old, new) in changed.items() if policy.LEVELS.index(new) < policy.LEVELS.index(old)]
            reason = " ".join(str(b.get("reason") or "").split())
            if weaker and len(reason) < policy.REASON_MIN:
                raise ValueError(f"Lowering {', '.join(weaker)} needs a written reason (at least {policy.REASON_MIN} characters). It is recorded.")
            g["settings"]["policy"] = pol
            app.store.save(g)
            policy.log(app.store.dir(pid) / "policy-log.jsonl", {"event": "levels", "by": who(), "changes": changed, "reason": reason})
        h.send_json(policy_view(g))

    def policy_override(h, q, b, pid):
        g = app.store.load(pid)
        ov = policy.new_override(b, who())
        pol = dict(g["settings"].get("policy") or {})
        pol["overrides"] = [o for o in policy.overrides(pol) if not (o["rule"] == ov["rule"] and o["target"] == ov["target"])] + [ov]
        g["settings"]["policy"] = pol
        app.store.save(g)
        policy.log(app.store.dir(pid) / "policy-log.jsonl", dict(ov, event="override"))
        h.send_json(policy_view(g))

    def policy_revoke(h, q, b, pid, oid):
        g = app.store.load(pid)
        pol = dict(g["settings"].get("policy") or {})
        old = [o for o in policy.overrides(pol) if o["id"] == oid]
        if not old:
            raise KeyError(oid)
        pol["overrides"] = [o for o in policy.overrides(pol) if o["id"] != oid]
        g["settings"]["policy"] = pol
        app.store.save(g)
        policy.log(app.store.dir(pid) / "policy-log.jsonl", {"event": "revoke", "by": who(), "id": oid, "rule": old[0]["rule"],
                                                              "target": old[0]["target"]})
        h.send_json(policy_view(g))

    def policy_scan(h, q, b, pid):
        g = app.store.load(pid)
        a = app.analyze(g)
        import tempfile
        with tempfile.TemporaryDirectory(prefix="orca-scan-") as t:
            (Path(t) / "main.tf").write_text(a["hcl"])
            res = policy.run_scanners(t, g["settings"].get("policy"))
        for f in res["findings"]:
            f["file"] = "main.tf" if f.get("file") else None            # never show the temporary path
        (app.store.dir(pid) / "scan.json").write_text(json.dumps(dict(res, time=int(time.time()), hash=a["hash"])))
        h.send_json(res)

    def golden_info(h, q, b):
        h.send_json({"sizes": golden.SIZES, "health_path": golden.HEALTH_PATH, "port": golden.APP_PORT})

    def golden_preview(h, q, b):
        region = str(b.get("region") or "us-east-1")
        if region not in remote_state.REGIONS:
            raise ValueError("Unknown region.")
        p = golden.preview(b, app.analyze, region)
        p.pop("graph")
        h.send_json(p)

    def golden_create(h, q, b):
        """Save the project exactly as previewed. Nothing is applied to AWS."""
        region = str(b.get("region") or "us-east-1")
        if region not in remote_state.REGIONS:
            raise ValueError("Unknown region.")
        p = golden.preview(b, app.analyze, region)
        if b.get("confirm") != p["analysis"]["hash"]:
            raise RuntimeError("The plan changed since the preview. Preview it again, then create.")
        g = app.store.create(p["service"]["name"], p["graph"])
        if p["service"]["repo"]:
            g["settings"]["git"] = gitops.normalize({"repo": p["service"]["repo"]}, g["project"]["id"])
        a = app.analyze(g)
        g["gen_hash"] = a["hash"]
        app.store.save(g)
        h.send_json({"project": g["project"], "analysis": {"errors": a["errors"], "warnings": a["warnings"]}})

    def env_cfg(g):
        return g["settings"].get("environments") or envs.defaults(g["settings"].get("region", "us-east-1"))

    def env_refresh(g):
        """Mark each pin applied when the environment's last successful apply was exactly its version."""
        pid, cfg = g["project"]["id"], env_cfg(g)
        out = {}
        for e in envs.ENVS:
            info = {"pin": (cfg.get("pins") or {}).get(e)}
            if info["pin"]:
                try:
                    dg = envs.deploy_graph(app.store.dir(pid), g, e)
                    a = app.analyze(dg)
                    info.update(hash=a["hash"], errors=a["errors"], warnings=a["warnings"])
                    run = app.runner.plan_state(pid, e)
                    info["applied_hash"] = (run.get("applied") or {}).get("hash")
                    info["plan"] = {k: (run.get("plan") or {}).get(k) for k in ("hash", "ts", "policy")} if run.get("plan") else None
                    if info["applied_hash"] == a["hash"] and not info["pin"].get("applied"):
                        envs.mark_applied(cfg, e, info["pin"]["version"])
                    elif info["applied_hash"] != a["hash"]:
                        info["pin"].pop("applied", None)
                except (KeyError, RuntimeError, ValueError) as x:
                    info["error"] = str(x)
            out[e] = info
        return cfg, out

    def envs_view(g):
        pid = g["project"]["id"]
        cfg, per = env_refresh(g)
        live = envs.version_id(envs.snapshot(g))
        vers = []
        for f in sorted((app.store.dir(pid) / "versions").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
            try:
                v = json.loads(f.read_text())
                vers.append({"id": v["id"], "time": v["time"], "note": v.get("note", "")})
            except (OSError, ValueError, KeyError):
                pass
        return {"config": cfg, "envs": per, "live_version": live, "versions": vers, "log": envs.read_log(app.store.dir(pid)),
                "order": list(envs.ENVS)}

    def envs_get(h, q, b, pid):
        h.send_json(envs_view(app.store.load(pid)))

    def envs_set(h, q, b, pid):
        g = app.store.load(pid)
        g["settings"]["environments"] = envs.normalize(b, g["settings"].get("environments"), g["settings"].get("region", "us-east-1"))
        app.store.save(g)
        envs.log(app.store.dir(pid), {"event": "settings", "by": who(), "enabled": g["settings"]["environments"]["enabled"]})
        h.send_json(envs_view(g))

    def envs_release(h, q, b, pid):
        g = app.store.load(pid)
        if not envs.enabled(g["settings"]):
            raise RuntimeError("Turn environments on first.")
        if app.analyze(g)["errors"]:
            raise RuntimeError("Fix the blocking issues in the diagram before releasing it.")
        note = str(b.get("note") or "")[:200]
        vid = envs.save_version(app.store.dir(pid), g, note)
        g["settings"]["environments"] = envs.release(env_cfg(g), vid, who(), note)
        app.store.save(g)
        envs.log(app.store.dir(pid), {"event": "release", "by": who(), "env": "dev", "version": vid, "note": note})
        h.send_json(envs_view(g))

    def envs_promote(h, q, b, pid):
        g = app.store.load(pid)
        cfg, _ = env_refresh(g)
        src, dst = str(b.get("from") or ""), str(b.get("to") or "")
        g["settings"]["environments"] = envs.promote(cfg, src, dst, who())
        app.store.save(g)
        envs.log(app.store.dir(pid), {"event": "promote", "by": who(), "from": src, "env": dst, "version": cfg["pins"][dst]["version"]})
        h.send_json(envs_view(g))

    def envs_approve(h, q, b, pid):
        g = app.store.load(pid)
        cfg = envs.approve(env_cfg(g), str(b.get("version") or ""), who(), b.get("reason"))
        g["settings"]["environments"] = cfg
        app.store.save(g)
        envs.log(app.store.dir(pid), {"event": "approve", "by": who(), "env": "production", "version": cfg["pins"]["production"]["version"],
                                      "reason": cfg["pins"]["production"]["approval"]["reason"]})
        h.send_json(envs_view(g))

    def envs_run(h, q, b, pid, env):
        g = app.store.load(pid)
        if not envs.enabled(g["settings"]):
            raise RuntimeError("Turn environments on first.")
        action = b.get("action")
        if action not in ("plan", "apply", "destroy"):
            raise ValueError("unknown action")
        dg = envs.deploy_graph(app.store.dir(pid), g, env)
        if action in ("plan", "apply") and app.analyze(dg)["errors"]:
            raise RuntimeError(f"The {env} version has blocking issues (policy or diagram). Fix them and release a new version.")
        envs.check_run(env_cfg(g), env, action)
        if action == "destroy" and b.get("confirm") != f"{pid}/{env}":
            raise RuntimeError(f"Type {pid}/{env} to confirm destroy.")
        job = app.runner.start(dg, action, {"env": env})
        envs.log(app.store.dir(pid), {"event": "run", "by": who(), "env": env, "action": action,
                                      "version": env_cfg(g)["pins"][env]["version"], "job": job.id})
        h.send_json({"job": job.view(0)})

    def offline_status(h, q, b, pid):
        g = app.store.load(pid)
        hcl = app.analyze(g)["hcl"]
        o = app.runner.offline_dir(pid)
        meta, note = offline.read_meta(o), ""
        try:
            offline.check_ready(o, hcl)
            ready = True
        except ValueError as e:
            ready, note = False, (str(e) if meta else "")
        h.send_json({"ready": ready, "meta": meta, "note": note, "size": offline.folder_size(o / "providers") if meta else 0,
                     "providers": sorted(offline.needed_providers(hcl)), "modules": offline.uses_modules(hcl),
                     "platforms": [{"id": i, "label": l} for i, l in offline.PLATFORMS], "this": offline.this_platform()})

    def do_offline(h, q, b, pid):
        """Download the providers for the chosen platforms (needs Terraform and the internet, once)."""
        plats = [p for p in offline.PLATFORM_IDS if p in (b.get("platforms") or [])]
        if not plats:
            raise ValueError("Choose at least one platform.")
        g = app.clean(b["graph"], pid)
        a = app.analyze(g)
        if not offline.needed_providers(a["hcl"]):
            raise ValueError("This project's Terraform names no provider, so there is nothing to download.")
        g["gen_hash"] = a["hash"]
        app.store.save(g)
        h.send_json({"job": app.runner.start(g, "offline", {"platforms": plats}).view(0)})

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
        if kind == "offline":
            path = offline.build_zip(app.runner.offline_dir(pid), pid, a["hcl"], json.dumps(g, indent=1))
            try:
                return h.send_path(f"{pid}-offline.zip", path, "application/zip")
            finally:
                Path(path).unlink(missing_ok=True)       # the providers stay in offline/providers; only the copy goes
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("main.tf", a["hcl"])
            z.writestr(f"{pid}.orca.json", json.dumps(g, indent=1))
        h.send_file(f"{pid}.zip", buf.getvalue(), "application/zip")

    def aws_check(h, q, b):
        h.send_json(check_credentials(b.get("profile", ""), b.get("region", "us-east-1")))

    def requirements_get(h, q, b):
        h.send_json(requirements.report(app.panel))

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

    def loom_route(method):
        """/api/loom/<name>: Loom's API (orca/loom.py maps each name to a loom_core function)."""
        def go(h, q, b, name):
            try:
                out = loom.handle(method, name, b if method != "GET" else None)
            except loom.LoomError as e:            # Loom's refusals keep their status and message
                d = e.detail
                return h.send_json({"error": d if isinstance(d, str) else str(d.get("message", d)) if isinstance(d, dict) else str(d),
                                    "detail": d}, e.status_code)
            except OSError as e:  # a vanished file, no permission...: show it in the page, don't crash the thread
                raise ValueError(e.strerror or str(e))
            h.send_json(out)
        return go

    P = r"/api/project/([a-z0-9][a-z0-9\-]*)"
    SP = r"/api/servers/([a-z0-9][a-z0-9\-]*)/([a-z0-9][a-z0-9_\-]*)"
    ROUTES = [
        (r"/api/state", "GET", state),
        (r"/api/projects", "POST", create_project), (r"/api/projects/import", "POST", import_project),
        (P, "GET", get_project), (P, "PUT", put_project), (P, "DELETE", del_project),
        (P + "/analyze", "POST", analyze_only),
        (P + "/import", "POST", do_import),
        (P + "/reconcile", "POST", do_reconcile),
        (P + "/duplicate", "POST", do_duplicate),
        (P + "/layout", "POST", do_layout),
        (P + "/run", "POST", do_run),
        (P + "/job", "GET", get_job), (P + "/offline", "GET", offline_status), (P + "/offline", "POST", do_offline),
        (P + "/runs", "GET", runs),
        (P + "/state", "GET", state_get), (P + "/state", "POST", state_set),
        (P + "/state/migrate", "POST", state_migrate), (P + "/state/backup", "POST", state_backup),
        (P + "/state/bucket.tf", "GET", state_bucket_tf),
        (P + "/git", "GET", git_get), (P + "/git", "POST", git_set), (P + "/git/propose", "POST", git_propose),
        (r"/api/golden", "GET", golden_info), (r"/api/golden/preview", "POST", golden_preview),
        (r"/api/golden/create", "POST", golden_create),
        (P + "/envs", "GET", envs_get), (P + "/envs", "POST", envs_set), (P + "/envs/release", "POST", envs_release),
        (P + "/envs/promote", "POST", envs_promote), (P + "/envs/approve", "POST", envs_approve),
        (P + r"/envs/(dev|staging|production)/run", "POST", envs_run),
        (P + "/policy", "GET", policy_get), (P + "/policy", "POST", policy_set),
        (P + "/policy/override", "POST", policy_override), (P + r"/policy/override/(ov[0-9a-f]{1,20})/revoke", "POST", policy_revoke),
        (P + "/policy/scan", "POST", policy_scan),
        (P + "/git/roles.tf", "GET", git_roles_tf), (P + "/git/workflow.yml", "GET", git_workflow),
        (P + "/versions", "GET", versions), (P + "/versions", "POST", snapshot),
        (P + "/restore", "POST", restore),
        (P + "/export", "GET", export),
        (r"/api/aws/check", "POST", aws_check),
        (r"/api/requirements", "GET", requirements_get),
        (r"/api/panel", "GET", panel_status), (r"/api/panel/install", "POST", panel_install),
        (r"/api/panel/start", "POST", panel_start), (r"/api/panel/stop", "POST", panel_stop),
        (r"/api/servers", "GET", srv_list), (r"/api/servers/job", "GET", srv_job), (r"/api/servers/job/stop", "POST", srv_job_stop),
        (SP, "GET", srv_get), (SP + "/settings", "POST", srv_settings), (SP + "/check", "POST", srv_check),
        (SP + "/install-docker", "POST", srv_install), (SP + "/run", "POST", srv_run), (SP + "/orca", "POST", srv_orca),
        (SP + "/key", "GET", srv_key), (SP + "/key-upload", "POST", srv_key_upload), (SP + "/key-forget", "POST", srv_key_forget),
        *[(r"/api/loom/([a-z_]+(?:/[a-z_]+){0,2})", m, loom_route(m)) for m in ("GET", "POST", "PUT")],
    ]
    return H


def serve(host, port, data_dir, extra_hosts=()):
    app = App(data_dir, extra_hosts)
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    return httpd, app
