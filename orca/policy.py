"""Per-project policy: every warning Orcastrator knows can be off, warn or block.

- Block turns the warning into a blocking issue: Plan, Apply and Propose change refuse to run (on the server, not only in
  the page), and the generated workflow fails the plan and apply jobs on it.
- A blocked finding can be allowed by an override, which needs a written reason (10+ characters). Every override,
  revoke and level change is appended to <project>/policy-log.jsonl, which the app never rewrites.
- Checkov and Trivy can run too (each off, warn or block; off until turned on): here when installed, and in the
  workflow, which installs them.

Defaults: SSH or RDP open to the internet, public databases and unencrypted storage are blocked; the rest warn.
"""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ci"))
import ci as _ci  # noqa: E402  (the same rules the workflow applies to a plan)

LEVELS = ("off", "warn", "block")
RULES = {   # code: (title, group). Every warning the AWS provider gives.
    "open_admin": ("SSH, RDP or all traffic open to the internet", "Network"),
    "db_public": ("Database publicly accessible", "Data"),
    "db_plain": ("Database storage not encrypted", "Data"),
    "ebs_plain": ("EBS volume not encrypted", "Data"),
    "s3_public": ("S3 bucket without public access block", "Data"),
    "imdsv1": ("Instance metadata without IMDSv2", "Compute"),
    "plain_http": ("Internet-facing listener on plain HTTP", "Network"),
    "no_sg": ("No security group attached", "Network"),
    "public_ip_private": ("Public IP in a subnet without internet route", "Network"),
    "public_ip_no_igw": ("Public IP without an internet gateway", "Network"),
    "lb_private_subnet": ("Internet-facing load balancer in private subnets", "Network"),
    "nat_private": ("NAT gateway in a private subnet", "Network"),
    "docker_no_ip": ("Docker server Orcastrator cannot reach", "Compute"),
    "key_both": ("Key pair name ignored", "Compute"),
    "az_region": ("Availability zone outside the region", "General"),
    "custom_value": ("Unusual value for a setting", "General"),
}
DEFAULTS = {"open_admin": "block", "db_public": "block", "db_plain": "block", "ebs_plain": "block"}
SCANNERS = ("checkov", "trivy")
REASON_MIN = 10
assert all(DEFAULTS.get(k) == v for k, v in _ci.DEFAULT_LEVELS.items()) and set(DEFAULTS) == set(_ci.DEFAULT_LEVELS)


def levels(policy):
    """The effective level of every rule."""
    out = {k: DEFAULTS.get(k, "warn") for k in RULES}
    out.update({k: v for k, v in ((policy or {}).get("levels") or {}).items() if k in RULES and v in LEVELS})
    return out


def scanner_levels(policy):
    s = (policy or {}).get("scanners") or {}
    return {k: s.get(k) if s.get(k) in LEVELS else "off" for k in SCANNERS}


def overrides(policy):
    return [o for o in (policy or {}).get("overrides") or [] if isinstance(o, dict) and len(str(o.get("reason", "")).strip()) >= REASON_MIN]


def resolved(policy):
    """What is written to the repo (.orcastrator.json) and applied by the workflow."""
    return {"levels": levels(policy), "scanners": scanner_levels(policy), "overrides": overrides(policy)}


def _matches(o, code, target):
    return o.get("rule") == code and o.get("target") in (target, "*")


def apply(issues, policy, addr_of=None):
    """Re-grade validator issues by the project's policy. Returns the new list; each graded issue gets 'policy'.
    addr_of(node_id) gives the Terraform address used by overrides written in the workflow (optional)."""
    lv, ovs, out = levels(policy), overrides(policy), []
    for i in issues:
        code = i.get("code")
        if i["sev"] != "warn" or code not in RULES:
            out.append(i)
            continue
        level = lv[code]
        if level == "off":
            continue
        i = dict(i, policy=level)
        if level == "block":
            ov = next((o for o in ovs if _matches(o, code, i.get("node") or "*")
                       or (addr_of and i.get("node") and _matches(o, code, addr_of(i["node"])))), None)
            if ov:
                i.update(policy="override", override={"reason": ov["reason"], "by": ov.get("by", ""), "time": ov.get("time")},
                         msg=i["msg"] + " Allowed by an override: " + ov["reason"])
            else:
                i.update(sev="error", msg=i["msg"] + " Blocked by the project's policy.")
        out.append(i)
    return out


# ---- changes (validated on the server) ----------------------------------------------------------------------------

def normalize_levels(body):
    lv = body.get("levels") or {}
    if not isinstance(lv, dict) or any(k not in RULES or v not in LEVELS for k, v in lv.items()):
        raise ValueError("Each rule's level must be off, warn or block.")
    sc = body.get("scanners") or {}
    if not isinstance(sc, dict) or any(k not in SCANNERS or v not in LEVELS for k, v in sc.items()):
        raise ValueError("Each scanner's level must be off, warn or block.")
    return {k: v for k, v in lv.items()}, {k: v for k, v in sc.items()}


TARGET_RE = re.compile(r"^(\*|[A-Za-z0-9_.\-\[\]\"]{1,200})$")


def new_override(body, by):
    code, target = str(body.get("rule") or ""), str(body.get("target") or "").strip()
    reason = " ".join(str(body.get("reason") or "").split())
    if code not in RULES:
        raise ValueError("Unknown rule.")
    if not TARGET_RE.match(target):
        raise ValueError("Pick the resource the override is for.")
    if len(reason) < REASON_MIN:
        raise ValueError(f"Write the reason for the override (at least {REASON_MIN} characters). It is recorded.")
    if len(reason) > 500:
        raise ValueError("Keep the reason under 500 characters.")
    return {"id": f"ov{int(time.time() * 1000):x}", "rule": code, "target": target, "reason": reason, "by": by,
            "time": int(time.time())}


def log(path, event):
    """Append one line. The app never rewrites or deletes this file."""
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(event, time=event.get("time") or int(time.time())), sort_keys=True) + "\n")


def read_log(path, limit=200):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out[::-1]


# ---- plans (the same check the workflow runs) ---------------------------------------------------------------------

def check_plan(plan_json, policy):
    """Policy result for a `terraform show -json` plan; catches raw HCL blocks the diagram cannot see."""
    red = _ci.redact(plan_json)
    return _ci.check_policy(red, {"levels": levels(policy), "overrides": overrides(policy)})


# ---- Checkov / Trivy ----------------------------------------------------------------------------------------------

def scanner_info():
    return {k: bool(shutil.which(k)) for k in SCANNERS}


def _sev(s):
    return str(s or "").upper()


def run_scanners(workdir, policy, timeout=300):
    """Run each installed, enabled scanner on the Terraform folder. Returns findings graded by the scanner's level."""
    lv, out, notes = scanner_levels(policy), [], []
    for name in SCANNERS:
        if lv[name] == "off":
            continue
        exe = shutil.which(name)
        if not exe:
            notes.append(f"{name} is not installed.")
            continue
        cmd = ([exe, "-d", str(workdir), "--framework", "terraform", "-o", "json", "--quiet", "--compact", "--skip-download"]
               if name == "checkov" else [exe, "config", "--format", "json", "--quiet", str(workdir)])
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            notes.append(f"{name} did not finish: {type(e).__name__}.")
            continue
        try:
            data = json.loads(r.stdout or "null")
        except ValueError:
            notes.append(f"{name} gave no readable result (exit {r.returncode}).")
            continue
        found = _parse_checkov(data) if name == "checkov" else _parse_trivy(data)
        for f in found:
            f.update(scanner=name, level=lv[name])
        out += found
        notes.append(f"{name}: {len(found)} finding(s).")
    return {"findings": out, "notes": notes, "blocked": sum(1 for f in out if f["level"] == "block")}


def _parse_checkov(data):
    reports = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    out = []
    for rep in reports:
        for c in ((rep or {}).get("results") or {}).get("failed_checks") or []:
            out.append({"id": c.get("check_id"), "title": c.get("check_name"), "address": c.get("resource"),
                        "severity": _sev(c.get("severity")), "file": c.get("file_path"), "url": c.get("guideline")})
    return out


def _parse_trivy(data):
    out = []
    for res in (data or {}).get("Results") or []:
        for m in res.get("Misconfigurations") or []:
            if m.get("Status", "FAIL") != "FAIL":
                continue
            out.append({"id": m.get("ID") or m.get("AVDID"), "title": m.get("Title"),
                        "address": (m.get("CauseMetadata") or {}).get("Resource") or res.get("Target"),
                        "severity": _sev(m.get("Severity")), "file": res.get("Target"), "url": m.get("PrimaryURL")})
    return out
