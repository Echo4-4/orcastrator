"""Environments: dev, staging and production for one project, each with its own state and settings, promoting the same
version from one to the next.

- A *version* is a snapshot of the diagram (its graph, saved under <project>/versions/<id>.json). "Release to dev" takes
  a snapshot of the current diagram; "Promote" moves the version an environment runs to the next one. The live diagram
  is never deployed to staging or production directly, so what reaches production is what ran in staging.
- Each environment has its own settings (region, AWS profile or role, and a few overrides such as a smaller instance
  type in dev), its own working folder and state (<project>/envs/<env>/tf locally, or the key
  orcastrator/<project>/<env>/terraform.tfstate in the S3 bucket), and its own saved plan.
- Production needs an approval: a written reason, recorded with who gave it, for that exact version. Apply and Destroy
  in production refuse without it. Every release, promotion, approval and run is appended to <project>/env-log.jsonl.
- In GitHub, the workflow applies dev after merge and promotes a commit to staging or production with
  "Run workflow" (workflow_dispatch). Production waits for the reviewers of its GitHub environment.
"""
import copy
import hashlib
import json
import re
import time
from pathlib import Path

ENVS = ("dev", "staging", "production")
PREVIOUS = {"staging": "dev", "production": "staging"}
DEFAULT_SUFFIX = {"dev": "-dev", "staging": "-stg", "production": ""}
ARN_ROLE = re.compile(r"^arn:aws[a-z\-]*:iam::\d{12}:role/[A-Za-z0-9+=,.@_\-/]{1,512}$")
PROFILE_RE = re.compile(r"^[A-Za-z0-9_.\-]{0,64}$")
INSTANCE_RE = re.compile(r"^[a-z][a-z0-9]*\.[a-z0-9]+$")
DB_CLASS_RE = re.compile(r"^db\.[a-z0-9]+\.[a-z0-9]+$")
REASON_MIN = 10


def enabled(settings):
    return bool(((settings or {}).get("environments") or {}).get("enabled"))


def defaults(region="us-east-1"):
    return {"enabled": False, "items": {e: {"region": region, "profile": "", "role_arn": "", "apply_role": "",
                                            "instance_type": "", "db_instance_class": "", "multi_az": None} for e in ENVS},
            "pins": {}}


def normalize(body, current, region="us-east-1"):
    """Check the environment settings from the page. Pins and approvals are kept from `current`, never from the page."""
    from . import remote_state
    cur = current or defaults(region)
    out = {"enabled": bool((body or {}).get("enabled")), "items": {}, "pins": cur.get("pins", {})}
    items = (body or {}).get("items") or {}
    for e in ENVS:
        it, base = items.get(e) or {}, (cur.get("items") or {}).get(e) or {}
        x = {"region": str(it.get("region", base.get("region")) or region), "profile": str(it.get("profile", "") or ""),
             "role_arn": str(it.get("role_arn", "") or ""), "apply_role": str(it.get("apply_role", "") or ""),
             "instance_type": str(it.get("instance_type", "") or ""), "db_instance_class": str(it.get("db_instance_class", "") or ""),
             "multi_az": it.get("multi_az") if it.get("multi_az") in (True, False) else None}
        if x["region"] not in remote_state.REGIONS:
            raise ValueError(f"{e}: unknown region {x['region']}.")
        if not PROFILE_RE.match(x["profile"]):
            raise ValueError(f"{e}: an AWS profile name has letters, digits, dots, dashes and underscores.")
        for k, label in (("role_arn", "Role to assume"), ("apply_role", "GitHub apply role")):
            if x[k] and not ARN_ROLE.match(x[k]):
                raise ValueError(f"{e}: {label} must be an IAM role ARN.")
        if x["instance_type"] and not INSTANCE_RE.match(x["instance_type"]):
            raise ValueError(f"{e}: instance type such as t3.small.")
        if x["db_instance_class"] and not DB_CLASS_RE.match(x["db_instance_class"]):
            raise ValueError(f"{e}: database class such as db.t4g.micro.")
        out["items"][e] = x
    return out


def graph_for(graph, env):
    """The graph an environment deploys: its version's diagram (or the given graph), with the environment's settings."""
    if env not in ENVS:
        raise ValueError("Unknown environment.")
    g = copy.deepcopy(graph)
    st = g["settings"]
    cfg = ((st.get("environments") or {}).get("items") or {}).get(env) or {}
    st["_env"] = env
    st["region"] = cfg.get("region") or st.get("region", "us-east-1")
    for k in ("profile", "role_arn"):
        if cfg.get(k):
            st[k] = cfg[k]
    be = st.get("backend") or {}
    if be.get("type") == "s3":
        st["_state_key"] = f"orcastrator/{g['project']['id']}/{env}/terraform.tfstate"
    for n in g["nodes"]:
        a = n.setdefault("attrs", {})
        if n["type"] == "aws_instance" and cfg.get("instance_type"):
            a["instance_type"] = cfg["instance_type"]
        if n["type"] == "aws_db_instance":
            if cfg.get("db_instance_class"):
                a["instance_class"] = cfg["db_instance_class"]
            if cfg.get("multi_az") in (True, False):
                a["multi_az"] = cfg["multi_az"]
        if "tags" in a or n["type"].startswith("aws_"):
            tags = a.get("tags")
            if isinstance(tags, dict):
                a["tags"] = dict(tags, Environment=env)
    return g


# ---- versions -----------------------------------------------------------------------------------------------------

def snapshot(graph):
    """The parts of a diagram that make a version (no layout, no environment, Git or policy settings)."""
    g = copy.deepcopy(graph)
    for n in g["nodes"]:
        for k in ("x", "y", "w", "h"):
            n.pop(k, None)
    for k in ("environments", "git", "_env", "_state_key"):
        g["settings"].pop(k, None)
    g.pop("gen_hash", None)
    return g


def version_id(snap):
    return hashlib.sha256(json.dumps(snap, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def save_version(project_dir, graph, note=""):
    snap = snapshot(graph)
    vid = version_id(snap)
    d = Path(project_dir) / "versions"
    d.mkdir(exist_ok=True)
    f = d / f"{vid}.json"
    if not f.exists():
        f.write_text(json.dumps({"id": vid, "time": int(time.time()), "note": note[:200], "graph": snap}))
    return vid


def load_version(project_dir, vid):
    if not re.fullmatch(r"[0-9a-f]{12}", vid or ""):
        raise ValueError("Unknown version.")
    try:
        return json.loads((Path(project_dir) / "versions" / f"{vid}.json").read_text())
    except OSError:
        raise KeyError(vid)


def deploy_graph(project_dir, live, env):
    """The full graph to run for an environment: its pinned version, with today's environment, backend and policy settings."""
    pin = ((live["settings"].get("environments") or {}).get("pins") or {}).get(env)
    if not pin:
        raise RuntimeError(f"Nothing is released to {env} yet." + (" Release the diagram to dev first." if env == "dev" else
                                                                     f" Promote a version from {PREVIOUS[env]} first."))
    v = load_version(project_dir, pin["version"])
    g = v["graph"]
    g["project"] = dict(live["project"])
    for k in ("environments", "backend", "policy", "git"):
        if k in live["settings"]:
            g["settings"][k] = live["settings"][k]
    return graph_for(g, env)


def release(envcfg, vid, by, note=""):
    envcfg.setdefault("pins", {})["dev"] = {"version": vid, "time": int(time.time()), "by": by, "note": note[:200]}
    return envcfg


def promote(envcfg, src, dst, by):
    """Move the version that runs in src to dst. Only to the next environment, and only a version src has applied."""
    if PREVIOUS.get(dst) != src:
        raise ValueError(f"Promote one step at a time: dev to staging, then staging to production.")
    pin = (envcfg.get("pins") or {}).get(src)
    if not pin:
        raise RuntimeError(f"Nothing is released to {src} yet.")
    if not pin.get("applied"):
        raise RuntimeError(f"Apply version {pin['version']} in {src} first: only a version that runs there can move on.")
    envcfg["pins"][dst] = {"version": pin["version"], "time": int(time.time()), "by": by, "from": src}
    return envcfg


def approve(envcfg, vid, by, reason):
    reason = " ".join(str(reason or "").split())
    pin = (envcfg.get("pins") or {}).get("production")
    if not pin or pin["version"] != vid:
        raise RuntimeError("Approve the version that is promoted to production.")
    if len(reason) < REASON_MIN:
        raise ValueError(f"Write why this version may go to production (at least {REASON_MIN} characters). It is recorded.")
    pin["approval"] = {"by": by, "reason": reason[:500], "time": int(time.time())}
    return envcfg


def check_run(envcfg, env, action):
    """Refuse what an environment does not allow. Production: Apply and Destroy need the approval of its version."""
    pin = (envcfg.get("pins") or {}).get(env)
    if env == "production" and action in ("apply", "destroy") and not (pin or {}).get("approval"):
        raise RuntimeError("Production needs an approval for this version first: give a reason on the Environments card.")


def mark_applied(envcfg, env, vid):
    pin = (envcfg.get("pins") or {}).get(env)
    if pin and pin["version"] == vid:
        pin["applied"] = int(time.time())
    return envcfg


def log(project_dir, event):
    with open(Path(project_dir) / "env-log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(event, time=int(time.time())), sort_keys=True) + "\n")


def read_log(project_dir, limit=100):
    try:
        lines = (Path(project_dir) / "env-log.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out[::-1]
