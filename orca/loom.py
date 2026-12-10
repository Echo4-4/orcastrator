"""Loom, built into Orcastrator: local Git and GitHub helpers behind /api/loom/*.

This is Loom's backend rewritten on the standard library (no FastAPI or pydantic), so
Orcastrator stays dependency-free. Every function takes the decoded JSON body and returns
a JSON-able dict. Bad input raises ValueError, which the server turns into an HTTP 400
with the message shown in the page. The server has already checked the Host header and the
per-run token before any of these run.

Loom is meant for your own machine: the command bar runs git as you, with the same power
as your terminal.
"""
import base64
import difflib
import filecmp
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

# ---- git runner ---------------------------------------------------------------------------


def run_git(args, cwd, timeout=60, extra_env=None, redact=()):
    t = time.time()
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **(extra_env or {})}
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
        out, err, code = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        out, err, code = "", "timed out after %ss" % timeout, 124
    except FileNotFoundError:
        out, err, code = "", "git is not installed (sudo apt install git)", 127
    for s in redact:
        out, err = out.replace(s, "***"), err.replace(s, "***")
    return {"command": "git " + shlex.join(args), "stdout": out, "stderr": err,
            "exit_code": code, "duration": round(time.time() - t, 3)}


SIMPLE = {
    "status": ["status", "--porcelain=v1", "-b"],
    "log": ["log", "--graph", "--oneline", "--decorate", "--all", "-n", "60"],
    "branches": ["branch", "--format=%(HEAD)|%(refname:short)"],
    "add_all": ["add", "-A"],
    "fetch": ["fetch", "--all", "--prune"],
    "pull": ["pull"],
    "stash": ["stash", "push", "-u"],
    "stash_pop": ["stash", "pop"],
    "origin": ["config", "--get", "remote.origin.url"],
    "ls": ["ls-files", "-z", "-co", "--exclude-standard"],
    "graphlog": ["log", "--all", "--date-order", "-n", "200", "--format=%H%x1f%P%x1f%D%x1f%s%x1f%an%x1f%ar"],
    "reflog": ["reflog", "-n", "60", "--format=%H%x1f%gd%x1f%gs%x1f%ar"],
}


def need(v, what):
    v = v.strip() if isinstance(v, str) else ""
    if not v or v.startswith("-"):
        raise ValueError(f"invalid {what}")
    return v


def build(action, a):
    if action in SIMPLE:
        return SIMPLE[action]
    if action == "init":
        return ["init", "-b", need(a.get("branch") or "main", "branch")]
    if action == "add":
        return ["add", "--", need(a.get("file"), "file")]
    if action == "unstage":
        return ["restore", "--staged", "--", need(a.get("file"), "file")]
    if action == "commit":
        return ["commit", "-m", need(a.get("message"), "message")]
    if action == "diff":
        return ["diff", "--no-color"] + (["--staged"] if a.get("staged") else []) + ["--", need(a.get("file"), "file")]
    if action == "show":
        return ["show", "--stat", "--format=fuller", "--no-color", need(a.get("hash"), "hash")]
    if action == "switch":
        return ["switch", need(a.get("branch"), "branch")]
    if action == "new_branch":
        return ["switch", "-c", need(a.get("branch"), "branch")]
    if action == "push":
        if a.get("upstream"):
            return ["push", "-u", "origin", need(a.get("branch"), "branch")]
        return ["push"]
    if action == "raw":  # command bar: "git log --oneline -10"
        try:
            parts = shlex.split(str(a.get("cmd", "")))
        except ValueError as e:
            raise ValueError("cannot read that command: " + str(e))
        if parts and parts[0] == "git":
            parts = parts[1:]
        if not parts or parts[0].startswith("-"):
            raise ValueError("give me a git subcommand")
        return parts
    raise ValueError("unknown action")


def text(b, key, default=""):
    v = b.get(key, default)
    return v if isinstance(v, str) else default


def repo_dir(path):
    p = Path(path).expanduser()
    if not path.strip() or not p.is_dir():
        raise ValueError("not a directory: " + path)
    return p


def run(b):
    path = text(b, "path")
    action = text(b, "action")
    a = b.get("args") if isinstance(b.get("args"), dict) else {}
    cwd = str(repo_dir(path).resolve())
    if action == "set_remote":
        url = need(a.get("url"), "url")
        if not url.startswith(("https://", "git@", "ssh://")):
            raise ValueError("use an https:// URL")
        has = run_git(["remote", "get-url", "origin"], cwd)["exit_code"] == 0
        return run_git(["remote", "set-url" if has else "add", "origin", url], cwd)
    if action == "push_https":
        # The token goes in a one-shot auth header via the environment: never saved to .git/config.
        tok = need(a.get("token"), "token")
        auth = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
               "GIT_CONFIG_VALUE_0": "Authorization: Basic " + auth}
        return run_git(build("push", a), cwd, 120, env, (tok, auth))
    return run_git(build(action, a), cwd)


# ---- GitHub, read through the API (no clone) ----------------------------------------------

GH = re.compile(r"^(?:(?:https?://)?(?:www\.)?github\.com[/:]|git@github\.com:)?([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/tree/([^/?#]+))?(?:[/?#].*)?$")
REPO = re.compile(r"[\w.-]+/[\w.-]+")


def valid_repo(r):
    """owner/name, with no '.' or '..' part (those would climb out of /repos/ on the GitHub API)."""
    return bool(REPO.fullmatch(r)) and not {".", ".."} & set(r.split("/"))


def gh(path, token):
    h = {"User-Agent": "orcastrator-loom", "Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = "Bearer " + token
    try:
        req = urllib.request.Request("https://api.github.com" + path, headers=h)
        with urllib.request.urlopen(req, timeout=20) as f:
            return json.load(f)
    except urllib.error.HTTPError as e:
        raise ValueError({404: "repo not found (or private - add a token)",
                          403: "GitHub rate limit hit - add a token",
                          401: "GitHub rejected the token"}.get(e.code, f"GitHub error {e.code}"))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"cannot reach GitHub: {e}")


def remote(b):
    m = GH.match(text(b, "url").strip())
    if not m or not valid_repo(m.group(1) + "/" + m.group(2)):
        raise ValueError("that doesn't look like a GitHub repo link")
    token = text(b, "token")
    o, n, br = m.groups()
    info = gh(f"/repos/{o}/{n}", token)
    br = br or info["default_branch"]
    t = gh(f"/repos/{o}/{n}/git/trees/{quote(br)}?recursive=1", token)
    return {"repo": info["full_name"], "branch": br, "description": info.get("description"),
            "truncated": t.get("truncated", False),
            "files": [{"p": x["path"], "s": x.get("size", 0), "h": x["sha"]} for x in t["tree"] if x["type"] == "blob"]}


def remote_graph(b):
    """Commit graph for a GitHub repo (read through the API, no clone)."""
    repo, branch, token = text(b, "repo"), text(b, "branch"), text(b, "token")
    if not valid_repo(repo):
        raise ValueError("invalid repo")
    base = f"/repos/{repo}"
    cm = gh(f"{base}/commits?sha={quote(branch)}&per_page=100", token)
    refs = {}
    for path, pre in ((f"{base}/branches?per_page=100", ""), (f"{base}/tags?per_page=100", "tag: ")):
        try:
            for x in gh(path, token):
                refs.setdefault(x["commit"]["sha"], []).append(pre + x["name"])
        except ValueError:
            pass  # decorations are optional
    out = []
    for c in cm:
        d = [("HEAD -> " + n if n == branch else n) for n in refs.get(c["sha"], [])]
        au = c["commit"]["author"] or {}
        out.append({"h": c["sha"], "p": [x["sha"] for x in c["parents"]], "d": ", ".join(d),
                    "s": c["commit"]["message"].split("\n")[0], "a": au.get("name", ""),
                    "t": au.get("date", "")})
    return {"commits": out}


# ---- read-only file viewer ----------------------------------------------------------------

IMG = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
       "svg": "image/svg+xml", "ico": "image/x-icon", "bmp": "image/bmp", "avif": "image/avif"}
MAX_TEXT, MAX_IMG = 1_500_000, 8_000_000


def payload(name, data):
    """Turn raw bytes into something the read-only viewer can show."""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    n = len(data)
    if ext in IMG:
        if n > MAX_IMG:
            return {"kind": "big", "size": n}
        return {"kind": "image", "mime": IMG[ext], "data": base64.b64encode(data).decode(), "size": n}
    if b"\0" in data[:8000]:
        return {"kind": "binary", "size": n}
    if n > MAX_TEXT:
        return {"kind": "big", "size": n}
    return {"kind": "text", "text": data.decode("utf-8", "replace"), "size": n}


def read_file(b):
    """Read one file from a local repo (read-only, must stay inside the repo folder)."""
    if not text(b, "path").strip():
        raise ValueError("open a repo first")
    root = Path(text(b, "path")).expanduser().resolve()
    f = (root / text(b, "file")).resolve()
    if not root.is_dir() or not f.is_relative_to(root):
        raise ValueError("file is outside the repo")
    if not f.is_file():
        raise ValueError("file not found (deleted or moved?)")
    size = f.stat().st_size
    if size > MAX_IMG:
        return {"kind": "big", "size": size}
    return payload(f.name, f.read_bytes())


def remote_file(b):
    """Read one file of a GitHub repo through the blobs API (read-only)."""
    repo, sha, name = text(b, "repo"), text(b, "sha"), text(b, "name")
    size = b.get("size") if isinstance(b.get("size"), int) else 0
    if not valid_repo(repo) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("invalid file reference")
    if size > MAX_IMG:
        return {"kind": "big", "size": size}
    blob = gh(f"/repos/{repo}/git/blobs/{sha}", text(b, "token"))
    return payload(name, base64.b64decode(blob.get("content", "")))


# ---- compare: this repo vs another folder or file ------------------------------------------

SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache"}
MAX_FILES, MAX_DIFF = 20000, 600_000
BAK = Path.home() / ".loom-backups"


def sides(path, other):
    if not (other or "").strip():
        raise ValueError("enter the other folder or file path")
    a, b = Path(path).expanduser(), Path(other.strip()).expanduser()
    if not a.is_dir():
        raise ValueError("not a directory: " + path)
    if not b.exists():
        raise ValueError("not found: " + other)
    return a.resolve(), b.resolve()


def pair(path, other, rel):
    """Validate a repo-relative file and return (repo_root, repo_file, other_file). Only the repo side is ever written."""
    a, b = sides(path, other)
    rel = (rel or "").strip().strip("/")
    pa = (a / rel).resolve()
    if not rel or pa == a or not pa.is_relative_to(a) or ".git" in Path(rel).parts:
        raise ValueError("bad file path")
    if b.is_file():
        return a, pa, b
    pb = (b / rel).resolve()
    if not pb.is_relative_to(b):
        raise ValueError("bad file path")
    return a, pa, pb


def listing(root):
    """{relative path: absolute path}. Uses git's ignore rules when root is a repo."""
    if (root / ".git").exists():
        r = run_git(["ls-files", "-z", "-co", "--exclude-standard"], str(root))
        if not r["exit_code"]:
            names = [n for n in r["stdout"].split("\0") if n and ".git" not in n.split("/")]
            return {n: str(root / n) for n in names
                    if (root / n).is_file() and not (root / n).is_symlink()}
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP and not os.path.islink(os.path.join(d, x))]
        for f in files:
            fp = os.path.join(d, f)
            if not os.path.islink(fp):
                out[os.path.relpath(fp, root).replace(os.sep, "/")] = fp
        if len(out) > MAX_FILES:
            raise ValueError(f"too many files to compare (limit {MAX_FILES})")
    return out


def ignored(root, names):
    """Which of these names does the repo at root git-ignore?"""
    if not names or not (root / ".git").exists():
        return set()
    try:
        p = subprocess.run(["git", "check-ignore", "--no-index", "-z", "--stdin"], cwd=root,
                           input="\0".join(names) + "\0", capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=60)
        return {n for n in p.stdout.split("\0") if n}
    except Exception:  # noqa: BLE001
        return set()


def is_bin(p):
    try:
        if os.path.getsize(p) > MAX_DIFF:
            return True
        with open(p, "rb") as f:
            return b"\0" in f.read(8000)
    except OSError:
        return True


def same(pa, pb, eol):
    if os.path.getsize(pa) == os.path.getsize(pb) and filecmp.cmp(pa, pb, shallow=False):
        return True
    if not eol or is_bin(pa) or is_bin(pb):
        return False
    return Path(pa).read_bytes().replace(b"\r\n", b"\n") == Path(pb).read_bytes().replace(b"\r\n", b"\n")


def entry(rel, pa, pb):
    return {"p": rel, "sa": os.path.getsize(pa) if pa else 0, "sb": os.path.getsize(pb) if pb else 0,
            "bin": any(is_bin(x) for x in (pa, pb) if x)}


def compare(b):
    path, other = text(b, "path"), text(b, "other")
    a, o = sides(path, other)
    if o.is_file():
        rel = (text(b, "target") or o.name).strip().strip("/")
        pa = (a / rel).resolve()
        if not rel or not pa.is_relative_to(a) or ".git" in Path(rel).parts:
            raise ValueError("bad repo file name")
        fa, fb = ({rel: str(pa)} if pa.is_file() else {}), {rel: str(o)}
    else:
        if a == o or a.is_relative_to(o) or o.is_relative_to(a):
            raise ValueError("pick a folder that is not the repo itself or inside/around it")
        fa, fb = listing(a), listing(o)
        for n in ignored(a, list(fb)) - set(fa):  # skip build junk / secrets this repo ignores
            fb.pop(n, None)
    eol = b.get("eol", True) is not False
    out = {"changed": [], "only_a": [], "only_b": [], "same": 0}
    for rel in sorted(fa.keys() | fb.keys()):
        x, y = fa.get(rel), fb.get(rel)
        if x and y:
            if same(x, y, eol):
                out["same"] += 1
            else:
                out["changed"].append(entry(rel, x, y))
        elif y:
            out["only_b"].append(entry(rel, None, y))
        else:
            out["only_a"].append(entry(rel, x, None))
    return out


def split(p):
    """(bytes, lines) of a UTF-8 text file; a missing file is empty."""
    raw = p.read_bytes() if p.is_file() else b""
    if len(raw) > MAX_DIFF or b"\0" in raw[:8000]:
        raise ValueError("binary or too large to merge line by line")
    try:
        return raw, raw.decode("utf-8").splitlines(True)
    except UnicodeDecodeError:
        raise ValueError("not UTF-8 text")


def opcodes(la, lb):
    k = lambda L: [x.rstrip("\r\n") for x in L]  # line endings never count as a difference  # noqa: E731
    return difflib.SequenceMatcher(None, k(la), k(lb), autojunk=False).get_opcodes()


def glue(parts):
    s = ""
    for x in parts:
        s += ("\n" if s and x and not s.endswith("\n") else "") + x
    return s


def compare_file(b):
    a, pa, pb = pair(text(b, "path"), text(b, "other"), text(b, "rel"))
    try:
        ba, la = split(pa)
        _, lb = split(pb)
    except ValueError:
        return {"kind": "binary"}
    return {"kind": "text", "a": la, "b": lb, "ops": [list(o) for o in opcodes(la, lb)],
            "base": hashlib.sha1(ba).hexdigest()}


def apply(b):
    """Write results into the repo side only. Every overwritten or deleted file is backed up first."""
    path, other = text(b, "path"), text(b, "other")
    items = b.get("items")
    if not isinstance(items, list):
        raise ValueError("nothing to apply")
    stamp, used, res = time.strftime("%Y%m%d-%H%M%S"), None, []
    for it in items:
        rel = it.get("rel", "") if isinstance(it, dict) else ""
        try:
            if not isinstance(it, dict):
                raise ValueError("bad item")
            mode = it.get("mode")
            a, pa, pb = pair(path, other, rel)
            data = None
            if mode == "take":
                if not pb.is_file():
                    raise ValueError("the other side has no such file")
            elif mode == "merge":
                cur = pa.read_bytes() if pa.is_file() else b""
                if not isinstance(it.get("content"), str) or it.get("base") != hashlib.sha1(cur).hexdigest():
                    raise ValueError("file changed since the review opened - review it again")
                data = it["content"]
            elif mode == "join":
                la, lb = split(pa)[1], split(pb)[1]
                data = glue(["".join(la[i1:i2]) if t == "equal" else
                             glue(["".join(la[i1:i2]), "".join(lb[j1:j2])])
                             for t, i1, i2, j1, j2 in opcodes(la, lb)])
            elif mode != "delete":
                raise ValueError("unknown mode")
            if pa.is_file():
                bdir = BAK / hashlib.sha1(str(a).encode()).hexdigest()[:10] / stamp
                dst = bdir / pa.relative_to(a)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(pa, dst)
                used = bdir
            if mode == "delete":
                if pa.is_file():
                    pa.unlink()
            else:
                pa.parent.mkdir(parents=True, exist_ok=True)
                if mode == "take":
                    shutil.copyfile(pb, pa)
                else:
                    pa.write_bytes(data.encode("utf-8"))
            res.append({"p": rel, "ok": True})
        except (ValueError, OSError) as e:
            res.append({"p": rel, "ok": False, "err": str(e)})
    return {"results": res, "backup": str(used) if used else ""}


# ---- folder picker -------------------------------------------------------------------------


def drives():
    return [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]


def browse(b):
    """List the sub-folders (and optionally files) of one folder, for the in-page picker."""
    home, raw = str(Path.home()), text(b, "path").strip()
    want_files, hidden = bool(b.get("files")), bool(b.get("hidden"))
    if os.name == "nt" and raw == "@drives":
        return {"path": "@drives", "parent": None, "home": home, "git": False, "files": [],
                "dirs": [{"n": d, "git": False} for d in drives()]}
    p = Path(raw).expanduser() if raw else Path(home)
    if not p.is_absolute():
        p = Path(home)
    while not p.is_dir():  # a file or a vanished folder: fall back to the nearest folder
        if p.parent == p:
            p = Path(home)
            break
        p = p.parent
    p = p.resolve()
    dirs, files = [], []
    try:
        with os.scandir(p) as it:
            for e in it:
                if len(dirs) + len(files) >= 3000:
                    break
                if not hidden and e.name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        dirs.append({"n": e.name, "git": os.path.exists(os.path.join(e.path, ".git"))})
                    elif want_files and e.is_file():
                        files.append({"n": e.name, "s": e.stat().st_size})
                except OSError:
                    pass
    except OSError as ex:
        raise ValueError(f"cannot open {p}: {ex.strerror or ex}")
    key = lambda x: x["n"].lower()  # noqa: E731
    parent = str(p.parent) if p.parent != p else ("@drives" if os.name == "nt" else None)
    return {"path": str(p), "parent": parent, "home": home, "git": (p / ".git").exists(),
            "dirs": sorted(dirs, key=key), "files": sorted(files, key=key)}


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


# route name -> handler, used by server.py
HANDLERS = {"docker_projects": docker_projects, "run": run, "file": read_file, "browse": browse, "remote": remote, "remote_graph": remote_graph,
            "remote_file": remote_file, "compare": compare, "compare_file": compare_file, "apply": apply}