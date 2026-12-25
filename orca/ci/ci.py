#!/usr/bin/env python3
"""Orcastrator's helper for GitHub Actions (copied into your repo as .orcastrator/ci.py; Python standard library only).

    python3 .orcastrator/ci.py redact plan.raw.json plan.json        sensitive values removed; writes plan.sha256 too
    python3 .orcastrator/ci.py summary plan.json [project]           Markdown summary of the plan (for the PR and the job)
    python3 .orcastrator/ci.py compare reviewed/plan.sha256 plan.json  stop if the new plan differs from the reviewed one
    python3 .orcastrator/ci.py reviewed-plan <workflow file> <artifact> <out dir>   fetch the plan reviewed in the merged PR
    python3 .orcastrator/ci.py policy <project dir> plan.json        apply the project's policy to the plan
    python3 .orcastrator/ci.py deployed <environment> <sha>          stop unless the commit deployed there successfully

Never prints a sensitive value: the redacted plan keeps only resource addresses, actions and non-sensitive attributes.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

MASK = "(sensitive)"
SECRET_KEY = re.compile(r"(?i)(password|passwd|secret|token|private_key|credential|api_key|access_key|user_data)")
SECRET_VALUE = re.compile(r"(AKIA|ASIA)[A-Z0-9]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}")


def die(msg, code=1):
    print("::error::" + msg.replace("\n", "%0A"))
    print(msg, file=sys.stderr)
    sys.exit(code)


# ---- redaction ----------------------------------------------------------------------------------------------------

def _mask(value, sens, key=""):
    """Replace every value marked sensitive by Terraform (sens mirrors value's shape), plus secret-looking ones."""
    if sens is True:
        return MASK
    if key and SECRET_KEY.search(key) and value not in (None, "", [], {}):
        return MASK
    if isinstance(value, dict):
        s = sens if isinstance(sens, dict) else {}
        return {k: _mask(v, s.get(k), k) for k, v in value.items()}
    if isinstance(value, list):
        s = sens if isinstance(sens, list) else []
        return [_mask(v, s[i] if i < len(s) else None, key) for i, v in enumerate(value)]
    if isinstance(value, str) and SECRET_VALUE.search(value):
        return MASK
    return value


def redact(plan):
    """A plan JSON (terraform show -json) reduced to what a reviewer needs, with no sensitive values.
    Drops prior_state, planned_values, configuration and variables entirely."""
    out = {"format_version": plan.get("format_version"), "terraform_version": plan.get("terraform_version"),
           "resource_changes": [], "output_changes": {}}
    for rc in plan.get("resource_changes") or []:
        ch = rc.get("change") or {}
        out["resource_changes"].append({
            "address": rc.get("address"), "mode": rc.get("mode"), "type": rc.get("type"), "name": rc.get("name"),
            "change": {"actions": ch.get("actions", []),
                       "before": _mask(ch.get("before"), ch.get("before_sensitive")),
                       "after": _mask(ch.get("after"), ch.get("after_sensitive")),
                       "after_unknown": ch.get("after_unknown")}})
    for name, oc in (plan.get("output_changes") or {}).items():
        sens = oc.get("before_sensitive") or oc.get("after_sensitive")
        out["output_changes"][name] = {"actions": oc.get("actions", []),
                                       "after": MASK if sens else _mask(oc.get("after"), None, name)}
    out["resource_changes"].sort(key=lambda r: r["address"] or "")
    return out


def fingerprint(redacted):
    """Same changes -> same fingerprint. Used to check that what is applied is what was reviewed."""
    body = {"resource_changes": redacted.get("resource_changes", []), "output_changes": redacted.get("output_changes", {})}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def counts(redacted):
    c = {"add": 0, "change": 0, "destroy": 0, "replace": 0}
    for rc in redacted.get("resource_changes", []):
        a = rc["change"]["actions"]
        if a == ["create"]:
            c["add"] += 1
        elif a == ["update"]:
            c["change"] += 1
        elif a == ["delete"]:
            c["destroy"] += 1
        elif "delete" in a and "create" in a:
            c["replace"] += 1
    return c


def changes(redacted):
    return [{"address": rc["address"], "actions": rc["change"]["actions"]}
            for rc in redacted.get("resource_changes", []) if rc["change"]["actions"] not in (["no-op"], ["read"])]


ICON = {"create": "+", "update": "~", "delete": "-"}


def summary(redacted, project="", policy=None):
    c, ch = counts(redacted), changes(redacted)
    fp = fingerprint(redacted)
    lines = [f"### Terraform plan{' for ' + project if project else ''}", "",
             f"**{c['add']} to add, {c['change']} to change, {c['destroy']} to destroy"
             + (f", {c['replace']} to replace" if c["replace"] else "") + "**", ""]
    if ch:
        lines += ["| | Resource | Action |", "|---|---|---|"]
        for x in ch[:200]:
            act = "replace" if "delete" in x["actions"] and "create" in x["actions"] else "/".join(x["actions"])
            lines.append(f"| {ICON.get(x['actions'][0], '·') if len(x['actions']) == 1 else '±'} | `{x['address']}` | {act} |")
        if len(ch) > 200:
            lines.append(f"| | … and {len(ch) - 200} more | |")
    else:
        lines.append("No changes: the infrastructure matches the code.")
    if policy is not None:
        lines += ["", policy_markdown(policy)]
    lines += ["", f"Plan fingerprint `{fp[:16]}`. Sensitive values are removed. After merge, the workflow plans again and "
                  "applies only if the plan is the same as this one."]
    meta = {"project": project, "fingerprint": fp, "counts": c, "changes": ch[:200],
            "policy": {"blocked": len(policy.get("blocked", [])), "warned": len(policy.get("warned", []))} if policy else None}
    lines.append(f"<!-- orcastrator-plan {json.dumps(meta, separators=(',', ':'))} -->")
    return "\n".join(lines) + "\n"


# ---- policy (the same rules and levels Orcastrator applies; see .orcastrator.json in the project folder) ----------

def _after(rc):
    return rc["change"].get("after") or {}


def _open_admin(rc):
    if rc["type"] not in ("aws_security_group", "aws_vpc_security_group_ingress_rule", "aws_security_group_rule"):
        return []
    a, out = _after(rc), []
    rules = a.get("ingress") or [] if rc["type"] == "aws_security_group" else [a]
    for r in rules:
        if rc["type"] == "aws_security_group_rule" and r.get("type") != "ingress":
            continue
        cidrs = (r.get("cidr_blocks") or []) + (r.get("ipv6_cidr_blocks") or []) + [r.get("cidr_ipv4"), r.get("cidr_ipv6")]
        if not any(c in ("0.0.0.0/0", "::/0") for c in cidrs):
            continue
        proto = str(r.get("protocol", r.get("ip_protocol", "")))
        lo, hi = r.get("from_port"), r.get("to_port")
        if proto == "-1":
            out.append("all traffic is open to the internet")
            continue
        lo, hi = int(lo if lo is not None else 0), int(hi if hi is not None else 65535)
        for port, what in ((22, "SSH"), (3389, "RDP")):
            if proto in ("tcp", "6") and lo <= port <= hi:
                out.append(f"{what} (port {port}) is open to the internet")
    return out


def _db_public(rc):
    return ["the database is publicly accessible"] if rc["type"] in ("aws_db_instance", "aws_rds_cluster_instance") \
        and _after(rc).get("publicly_accessible") is True else []


def _db_plain(rc):
    return ["database storage is not encrypted"] if rc["type"] in ("aws_db_instance", "aws_rds_cluster") \
        and _after(rc).get("storage_encrypted") is False else []


def _ebs_plain(rc):
    a = _after(rc)
    if rc["type"] == "aws_ebs_volume" and a.get("encrypted") is False:
        return ["the volume is not encrypted"]
    if rc["type"] == "aws_instance":
        return ["the root volume is not encrypted" for b in a.get("root_block_device") or [] if b.get("encrypted") is False]
    return []


def _s3_public(rc):
    if rc["type"] == "aws_s3_bucket_public_access_block":
        a = _after(rc)
        off = [k for k in ("block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets") if a.get(k) is False]
        return [f"public access is not fully blocked ({', '.join(off)})"] if off else []
    return []


def _imdsv1(rc):
    if rc["type"] != "aws_instance":
        return []
    mo = (_after(rc).get("metadata_options") or [{}])
    return ["IMDSv2 is not required"] if not mo or mo[0].get("http_tokens") != "required" else []


def _plain_http(rc):
    return ["the listener serves plain HTTP"] if rc["type"] == "aws_lb_listener" and _after(rc).get("protocol") == "HTTP" else []


PLAN_RULES = {"open_admin": _open_admin, "db_public": _db_public, "db_plain": _db_plain, "ebs_plain": _ebs_plain,
              "s3_public": _s3_public, "imdsv1": _imdsv1, "plain_http": _plain_http}
DEFAULT_LEVELS = {"open_admin": "block", "db_public": "block", "db_plain": "block", "ebs_plain": "block"}


def load_policy(project_dir):
    try:
        cfg = json.loads((Path(project_dir) / ".orcastrator.json").read_text())
    except (OSError, ValueError):
        cfg = {}
    pol = cfg.get("policy") or {}
    levels = dict(DEFAULT_LEVELS)
    levels.update({k: v for k, v in (pol.get("levels") or {}).items() if v in ("off", "warn", "block")})
    overrides = [o for o in pol.get("overrides") or [] if isinstance(o, dict) and len(str(o.get("reason", "")).strip()) >= 10]
    return {"levels": levels, "overrides": overrides}


def check_policy(redacted, policy):
    """{"blocked": [...], "warned": [...], "overridden": [...]} for the resources this plan creates or changes."""
    levels, out = policy["levels"], {"blocked": [], "warned": [], "overridden": []}
    for rc in redacted.get("resource_changes", []):
        if not set(rc["change"]["actions"]) & {"create", "update"}:
            continue
        for code, fn in PLAN_RULES.items():
            lvl = levels.get(code, "warn")
            if lvl == "off":
                continue
            for why in fn(rc):
                f = {"rule": code, "address": rc["address"], "message": why}
                ov = next((o for o in policy["overrides"] if o.get("rule") == code
                           and (o.get("target") == "*" or rc["address"] in (o.get("addresses") or [o.get("target")]))), None)
                if ov and lvl == "block":
                    out["overridden"].append(dict(f, reason=ov["reason"], by=ov.get("by", "")))
                else:
                    out["blocked" if lvl == "block" else "warned"].append(f)
    return out


def policy_markdown(res):
    if not (res["blocked"] or res["warned"] or res["overridden"]):
        return "**Policy:** all checks passed."
    lines = ["**Policy:**"]
    lines += [f"- ⛔ blocked: `{f['address']}`: {f['message']} ({f['rule']})" for f in res["blocked"]]
    lines += [f"- ⚠ warning: `{f['address']}`: {f['message']} ({f['rule']})" for f in res["warned"]]
    lines += [f"- ✓ allowed by override: `{f['address']}`: {f['message']}. Reason: {f['reason']}" for f in res["overridden"]]
    return "\n".join(lines)


# ---- the reviewed plan --------------------------------------------------------------------------------------------

def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode:
        die(f"gh {' '.join(args[:2])} failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def reviewed_plan(workflow, artifact, out_dir):
    """Find the pull request this commit came from and download the plan artifact of its last successful run."""
    repo, sha = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"]
    prs = json.loads(gh("api", f"repos/{repo}/commits/{sha}/pulls") or "[]")
    merged = [p for p in prs if p.get("merged_at")]
    if not merged:
        die("This commit did not come from a merged pull request, so no plan was reviewed. Changes must go through a pull request.")
    head = merged[0]["head"]["sha"]
    runs = json.loads(gh("run", "list", "--workflow", workflow, "--commit", head, "--event", "pull_request",
                         "--status", "success", "--json", "databaseId", "--limit", "1") or "[]")
    if not runs:
        die(f"No successful plan was found for pull request #{merged[0]['number']} (commit {head[:7]}). Re-run its checks.")
    gh("run", "download", str(runs[0]["databaseId"]), "-n", artifact, "-D", out_dir)
    print(f"Reviewed plan: pull request #{merged[0]['number']}, run {runs[0]['databaseId']}.")


def deployed(env, sha):
    """A promotion moves one commit on: it must have deployed successfully to the environment before. GitHub records a
    deployment for every job that runs in an environment, so this reads those records."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        die("Give the full 40-character commit SHA to promote.")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,60}", env or ""):
        die("Unknown environment.")
    repo = os.environ["GITHUB_REPOSITORY"]
    deps = json.loads(gh("api", f"repos/{repo}/deployments?environment={env}&sha={sha}&per_page=20") or "[]")
    for d in deps:
        sts = json.loads(gh("api", f"repos/{repo}/deployments/{d['id']}/statuses?per_page=1") or "[]")
        if sts and sts[0].get("state") == "success":
            print(f"Commit {sha[:7]} runs in {env} (deployment {d['id']}).")
            return
    die(f"Commit {sha[:7]} has no successful deployment in {env}. Promote one step at a time, with a commit that runs in {env}.")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "redact":
        red = redact(json.loads(Path(argv[1]).read_text()))
        Path(argv[2]).write_text(json.dumps(red, indent=1, sort_keys=True))
        Path(argv[2]).with_name("plan.sha256").write_text(fingerprint(red) + "\n")
        print(f"Redacted plan written; fingerprint {fingerprint(red)[:16]}.")
    elif cmd == "summary":
        red = json.loads(Path(argv[1]).read_text())
        pol = None
        if len(argv) > 3:
            pol = check_policy(red, load_policy(argv[3]))
        sys.stdout.write(summary(red, argv[2] if len(argv) > 2 else "", pol))
    elif cmd == "compare":
        try:
            want = Path(argv[1]).read_text().strip()
        except OSError:
            die("The reviewed plan's fingerprint is missing.")
        got = fingerprint(json.loads(Path(argv[2]).read_text()))
        if want != got:
            die(f"The plan changed since it was reviewed (reviewed {want[:16]}, now {got[:16]}). Nothing was applied. "
                "Something changed after review: another merge, a change made outside Terraform, or a new provider "
                "version. Open a new pull request so the new plan can be reviewed.")
        print(f"The plan is the same as the reviewed one ({got[:16]}).")
    elif cmd == "deployed":
        deployed(argv[1], argv[2])
    elif cmd == "reviewed-plan":
        reviewed_plan(argv[1], argv[2], argv[3])
    elif cmd == "policy":
        red = json.loads(Path(argv[2]).read_text())
        res = check_policy(red, load_policy(argv[1]))
        print(policy_markdown(res))
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write(policy_markdown(res) + "\n")
        if res["blocked"]:
            die(f"{len(res['blocked'])} change(s) blocked by the project's policy. Fix them in Orcastrator, or record an "
                "override with a reason there.")
    else:
        die(f"unknown command {cmd}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
