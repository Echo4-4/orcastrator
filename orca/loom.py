"""Loom, built into Orcastrator: Git and GitHub behind /api/loom/*.

A thin layer over orca/loom_core.py, which is Loom's own core copied in unchanged (see orca/loom_core.json for the
Loom version, and tools/update_loom_core.py to update it). This file only:

- configures the core for Orcastrator: its own keychain entry ("orcastrator-github", separate from Loom's), its own
  settings file in the data folder, and the GitHub App (ORCA_GITHUB_CLIENT_ID / ORCA_GITHUB_APP_SLUG override it;
  device flow, so there is no client secret),
- maps each /api/loom/<name> address to a core function (the same names as Loom's /api/<name>), and
- keeps Orcastrator's own Docker project finder.

The server has already checked the Host header and the per-run token before any of this runs. Loom is meant for your
own machine: the command bar runs git as you, with the same power as your terminal.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import loom_core as core

# Login with GitHub: Loom's GitHub App, so GitHub's consent page says "Loom by Echo404".
GITHUB_CLIENT_ID = os.environ.get("ORCA_GITHUB_CLIENT_ID") or "Iv23liKZ8eyQVXIi3l0g"
GITHUB_APP_SLUG = os.environ.get("ORCA_GITHUB_APP_SLUG") or "loom-by-echo404"
KEYRING_SERVICE = "orcastrator-github"
CORE_VERSION = core.CORE_VERSION

core.configure(app_name="orcastrator", app_title="Orcastrator", keyring_service=KEYRING_SERVICE,
               client_id=GITHUB_CLIENT_ID, app_slug=GITHUB_APP_SLUG, client_id_env="ORCA_GITHUB_CLIENT_ID",
               settings_file=Path.home() / ".orcastrator" / "loom-settings.json")

# `loom.X` reads and sets loom_core.X (so `loom.gh = fake` in a test reaches the code that calls it)
LoomError = core.LoomError
core.facade(__name__)


def use_data_dir(data_dir):
    """Keep Loom's settings next to Orcastrator's projects (called with --data-dir)."""
    core.configure(settings_file=Path(data_dir).expanduser() / "loom-settings.json")


# ---- Docker projects -----------------------------------------------------------------------

DOCKER_FILE = re.compile(r"(?i)^(dockerfile(\..+)?|.+\.dockerfile|(docker-)?compose(\..+)?\.ya?ml)$")
SKIP_DIRS = {"node_modules", "venv", "env", "site-packages", "__pycache__", "dist", "build", "target", "vendor",
             "library", "appdata", "applications", "orca-venv", "snap", "go", "cache"}
SCAN_DEPTH, SCAN_SECONDS, SCAN_DIRS, SCAN_MAX = 4, 4.0, 6000, 150


def compose_stacks():
    """Compose projects Docker already knows about: {working dir: {stack, running, total}}. Empty if there is no docker."""
    try:
        p = subprocess.run(["docker", "ps", "-a", "--format",
                            '{{.Label "com.docker.compose.project.working_dir"}}\t{{.Label "com.docker.compose.project"}}\t{{.State}}'],
                           capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    out = {}
    for line in p.stdout.splitlines():
        wd, _, rest = line.partition("\t")
        stack, _, state = rest.partition("\t")
        if not wd or not os.path.isdir(wd):
            continue
        e = out.setdefault(str(Path(wd).resolve()), {"stack": stack, "running": 0, "total": 0})
        e["total"] += 1
        e["running"] += state == "running"
    return out


def docker_projects(b):
    """Find folders that hold a Dockerfile or compose file: those of running or stopped Compose stacks, plus a bounded
    scan under the home folder (and any extra folders in b["roots"]). Nested files roll up to their git repo."""
    home = Path.home()
    roots = [home] + [Path(r).expanduser() for r in (b.get("roots") or []) if isinstance(r, str) and r.strip()]
    found, seen, t0, visited, truncated = {}, set(), time.time(), 0, False

    def project_of(d):
        """The git repo root above d (not above home), else d itself."""
        for a in [d, *d.parents]:
            if (a / ".git").exists():
                return a
            if a == home or a.parent == a:
                break
        return d

    def add(d, names):
        root = project_of(d)
        e = found.setdefault(str(root), {"files": []})
        for n in names:
            rel = str((d / n).relative_to(root)).replace("\\", "/")
            if rel not in e["files"]:
                e["files"].append(rel)

    stacks = compose_stacks()
    for wd in (stacks or {}):
        d = Path(wd)
        names = sorted(f.name for f in d.iterdir() if f.is_file() and DOCKER_FILE.match(f.name)) if d.is_dir() else []
        add(d, names)
        found.setdefault(str(project_of(d)), {"files": []})

    queue = [(r, 0) for r in roots if r.is_dir()]
    while queue:
        d, depth = queue.pop(0)
        if time.time() - t0 > SCAN_SECONDS or visited >= SCAN_DIRS or len(found) >= SCAN_MAX:
            truncated = True
            break
        try:
            key = str(d.resolve())
            if key in seen:
                continue
            seen.add(key)
            visited += 1
            names, subs = [], []
            with os.scandir(d) as it:
                for e in it:
                    if e.is_symlink():
                        continue
                    if e.is_file() and DOCKER_FILE.match(e.name):
                        names.append(e.name)
                    elif e.is_dir() and depth < SCAN_DEPTH and not e.name.startswith(".") and e.name.lower() not in SKIP_DIRS:
                        subs.append(d / e.name)
        except OSError:
            continue
        if names:
            add(d, sorted(names))
        queue.extend((x, depth + 1) for x in sorted(subs))

    projects = []
    for root, e in found.items():
        r = Path(root)
        kinds = sorted({"Compose" if re.search(r"(?i)compose", Path(f).name) else "Dockerfile" for f in e["files"]})
        item = {"path": root, "name": r.name or root, "kinds": kinds, "files": sorted(e["files"])[:8], "repo": (r / ".git").exists(),
                "branch": "", "changed": 0, "stack": "", "running": 0, "total": 0}
        if item["repo"]:
            code, out, _ = git_quick(root)
            if code == 0:
                lines = out.splitlines()
                item["changed"] = max(len(lines) - 1, 0)
                m = re.match(r"^## (?:No commits yet on |Initial commit on )?(\S+?)(?:\.\.\.|$| )", lines[0]) if lines else None
                item["branch"] = m.group(1) if m else ""
        st = (stacks or {}).get(root) or next((v for k, v in (stacks or {}).items() if str(project_of(Path(k))) == root), None)
        if st:
            item.update(stack=st["stack"], running=st["running"], total=st["total"])
        projects.append(item)
    projects.sort(key=lambda x: (not x["running"], not x["repo"], x["name"].lower()))
    return {"projects": projects, "docker": stacks is not None, "scanned": visited, "truncated": truncated}


def git_quick(root):
    try:
        p = subprocess.run(["git", "status", "--porcelain=v1", "-b"], cwd=root, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=5, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.SubprocessError):
        return 1, "", ""


# ---- addresses: /api/loom/<name> -> loom_core function ------------------------------------------------
ROUTES = [
    ("POST", "run", core.run),
    ("POST", "state", core.state),
    ("POST", "conflict_file", core.conflict_file),
    ("POST", "resolve", core.resolve),
    ("GET", "gh/login/status", core.gh_login_status),
    ("POST", "gh/login/start", core.gh_login_start),
    ("POST", "gh/login/poll", core.gh_login_poll),
    ("POST", "gh/login/cancel", core.gh_login_cancel),
    ("POST", "gh/login/logout", core.gh_login_logout),
    ("GET", "gh/login/repos", core.gh_login_repos),
    ("POST", "remote", core.remote),
    ("POST", "remote_graph", core.remote_graph),
    ("POST", "file", core.read_file),
    ("POST", "remote_file", core.remote_file),
    ("POST", "sync", core.sync),
    ("POST", "branches_info", core.branches_info),
    ("POST", "branch_review", core.branch_review),
    ("POST", "repos_status", core.repos_status),
    ("POST", "rebase_plan", core.rebase_plan),
    ("POST", "rebase_run", core.rebase_run),
    ("POST", "gh/info", core.gh_info),
    ("POST", "gh/pr_preview", core.pr_preview),
    ("POST", "gh/pr_create", core.pr_create),
    ("POST", "gh/pr_merge", core.pr_merge),
    ("POST", "gh/pr_close", core.pr_close),
    ("POST", "gh/checks", core.gh_checks),
    ("POST", "gh/commit_checks", core.gh_commit_checks),
    ("POST", "gh/runs", core.gh_runs),
    ("POST", "gh/run_jobs", core.gh_run_jobs),
    ("POST", "gh/job_log", core.gh_job_log),
    ("POST", "gh/run_action", core.gh_run_action),
    ("POST", "gh/workflow_inputs", core.gh_workflow_inputs),
    ("POST", "gh/dispatch", core.gh_dispatch),
    ("POST", "gh/deployment_review", core.gh_deployment_review),
    ("POST", "ci/template", core.ci_template),
    ("GET", "ci/templates", core.ci_templates),
    ("POST", "gh/pr_checks", core.gh_pr_checks),
    ("POST", "secret_scan", core.secret_scan),
    ("POST", "gh/pr_detail", core.gh_pr_detail),
    ("POST", "gh/pr_review", core.gh_pr_review),
    ("POST", "gh/comment", core.gh_comment),
    ("POST", "gh/issues", core.gh_issues),
    ("POST", "gh/issue", core.gh_issue),
    ("POST", "gh/issue_create", core.gh_issue_create),
    ("POST", "gh/issue_state", core.gh_issue_state),
    ("POST", "issue_branch", core.issue_branch),
    ("POST", "tags", core.tags),
    ("POST", "gh/releases", core.gh_releases),
    ("POST", "gh/release_create", core.gh_release_create),
    ("POST", "gh/release_notes", core.gh_release_notes),
    ("POST", "gh/release_delete", core.gh_release_delete),
    ("POST", "blame", core.blame),
    ("POST", "file_history", core.file_history),
    ("POST", "show_file", core.show_file),
    ("POST", "clone", core.clone),
    ("POST", "compare", core.compare),
    ("POST", "compare_file", core.compare_file),
    ("POST", "apply", core.apply),
    ("POST", "browse", core.browse),
    ("GET", "settings", core.get_settings),
    ("PUT", "settings", core.put_settings),
    ("POST", "docker_projects", docker_projects),
]
TABLE = {(m, name): fn for m, name, fn in ROUTES}


def handle(method, name, body=None):
    """Run the function behind /api/loom/<name>. Raises KeyError for an unknown address, LoomError for bad input."""
    fn = TABLE.get((method, name))
    if fn is None:
        if any(n == name for _, n in TABLE):
            raise LoomError(405, "method not allowed")
        raise KeyError(name)
    if fn is core.put_settings:
        return core.put_settings(json.dumps(body if body is not None else {}).encode())
    if fn is docker_projects:
        return docker_projects(body if isinstance(body, dict) else {})
    return core.call(fn, body)


# Older name -> handler map (POST only), kept for anything that used it.
HANDLERS = {name: (lambda b, _n=name: handle("POST", _n, b)) for m, name, _ in ROUTES if m == "POST"}
