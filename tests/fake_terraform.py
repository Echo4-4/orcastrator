#!/usr/bin/env python3
"""A stand-in for terraform/tofu in tests: never talks to a cloud.

FAKE_TF_VERSION   version to report (default 1.11.0)
FAKE_TF_REMOTE    folder that plays the S3 bucket (state copied there on -migrate-state)
FAKE_TF_DROP      when set, migration "loses" this resource address (to test the check)
FAKE_TF_LOG       file to append each command line to
Plan/apply/show behave just enough for the runner: plan writes tfplan, show -json prints FAKE_TF_PLAN_JSON or {}.
"""
import json
import os
import re
import sys
from pathlib import Path

args = sys.argv[1:]
if os.environ.get("FAKE_TF_LOG"):
    with open(os.environ["FAKE_TF_LOG"], "a") as f:
        f.write(" ".join(args) + "\n")
cwd = Path.cwd()
remote = Path(os.environ.get("FAKE_TF_REMOTE", cwd / "_remote"))


def backend_of_main():
    t = (cwd / "main.tf").read_text() if (cwd / "main.tf").exists() else ""
    m = re.search(r'backend "s3" \{(.*?)\}', t, re.S)
    if not m:
        return {"type": "local"}
    kv = dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', m.group(1)))
    return {"type": "s3", "config": kv}


def addresses(path):
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []
    return [f"{r['type']}.{r['name']}" for r in d.get("resources", []) if r.get("mode") == "managed"]


def state_file():
    be = backend_of_main()
    if be["type"] == "s3":
        return remote / be["config"]["bucket"] / be["config"]["key"]
    return cwd / "terraform.tfstate"


cmd = args[0] if args else ""
if cmd == "version":
    v = os.environ.get("FAKE_TF_VERSION", "1.11.0")
    print(json.dumps({"terraform_version": v}) if "-json" in args else f"Terraform v{v}")
elif cmd == "init":
    be = backend_of_main()
    (cwd / ".terraform").mkdir(exist_ok=True)
    (cwd / ".terraform.lock.hcl").write_text("# lock\n")
    if "-migrate-state" in args and be["type"] == "s3" and (cwd / "terraform.tfstate").exists():
        d = json.loads((cwd / "terraform.tfstate").read_text())
        drop = os.environ.get("FAKE_TF_DROP")
        if drop:
            d["resources"] = [r for r in d["resources"] if f"{r['type']}.{r['name']}" != drop]
        dest = state_file()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(d))
        print("Successfully configured the backend \"s3\"! Terraform will automatically use this backend.")
    (cwd / ".terraform" / "terraform.tfstate").write_text(json.dumps({"backend": be if be["type"] == "s3" else None}))
    print("Terraform has been successfully initialized!")
elif cmd == "state" and args[1:2] == ["list"]:
    for a in addresses(state_file()):
        print(a)
elif cmd == "plan":
    out = [a for a in args if a.startswith("-out=")]
    if out:
        (cwd / out[0][5:]).write_text("fake plan")
    print("No changes. Your infrastructure matches the configuration.")
elif cmd == "show":
    print(os.environ.get("FAKE_TF_PLAN_JSON", "{}"))
elif cmd in ("validate", "fmt"):
    print("Success! The configuration is valid.")
elif cmd in ("apply", "destroy"):
    print("Apply complete! Resources: 0 added, 0 changed, 0 destroyed.")
else:
    print("fake terraform: unsupported " + " ".join(args), file=sys.stderr)
    sys.exit(1)
