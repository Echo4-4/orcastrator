"""Offline export: a zip whose `terraform init` needs no internet.

Terraform downloads provider plugins during `init`. To avoid that, Orcastrator first runs (once, on a computer that is
online) `terraform providers mirror` into <project>/tf/offline/providers, plus `terraform providers lock` so the lock file
has checksums for every chosen platform. The export then packs main.tf, that providers folder, the lock file and two
small scripts that run `terraform init -plugin-dir=providers`. Standard library only.
"""
import json
import platform
import re
import stat
import sys
import time
import zipfile
from pathlib import Path

PLATFORMS = [("windows_amd64", "Windows (64-bit)"), ("darwin_arm64", "macOS (Apple silicon)"),
             ("darwin_amd64", "macOS (Intel)"), ("linux_amd64", "Linux (x86-64)"), ("linux_arm64", "Linux (ARM)")]
PLATFORM_IDS = [p for p, _ in PLATFORMS]
REQ_BLOCK = re.compile(r"\brequired_providers\s*\{")
SOURCE = re.compile(r'\bsource\s*=\s*"([^"]+)"')
MODULE = re.compile(r'^\s*module\s+"', re.M)
DEFAULT_HOST = "registry.terraform.io/"

INIT_SH = """#!/bin/sh
# Runs `terraform init` using the providers in ./providers, so nothing is downloaded.
cd "$(dirname "$0")" || exit 1
TF=terraform; command -v terraform >/dev/null 2>&1 || TF=tofu
exec "$TF" init -plugin-dir="$PWD/providers" "$@"
"""
INIT_BAT = """@echo off
rem Runs terraform init using the providers in the providers folder, so nothing is downloaded.
cd /d "%~dp0"
where terraform >nul 2>nul && (set TF=terraform) || (set TF=tofu)
%TF% init -plugin-dir="%~dp0providers" %*
"""
README = """OFFLINE TERRAFORM BUNDLE  ({pid})
=================================

This folder has everything `terraform init` normally downloads, so it can run with no internet.

  main.tf              the infrastructure
  providers/           the provider plugins, for: {platforms}
  .terraform.lock.hcl  pins the exact provider versions and their checksums (if present)
  init-offline.sh / init-offline.bat   run `terraform init` from providers/
  {pid}.orca.json      the diagram, so the project can be imported back into Orcastrator (Import project)

How to use
----------
1. Install Terraform (or OpenTofu) on the computer. It is the one thing that is not in this bundle.
2. In this folder run:
     Mac / Linux:   ./init-offline.sh
     Windows:       init-offline.bat
   which is the same as:  terraform init -plugin-dir=providers
3. Then use terraform plan / apply as normal.

Good to know
------------
- A plain `terraform init` (without -plugin-dir) still tries the internet. To make it plain for a whole terminal session:
     Mac / Linux:   export TF_CLI_ARGS_init="-plugin-dir=$PWD/providers"
     Windows (cmd): set TF_CLI_ARGS_init=-plugin-dir=%CD%\\providers
- Only the plugin download is avoided. plan and apply still talk to your cloud provider's API, which needs the internet.
- providers/ only has plugins for the platforms listed above. For another computer type, prepare the bundle again in Orcastrator.
- Terraform modules, if the project uses any, are not included and are still downloaded by init.
- Made by Orcastrator on {when}.
"""


def this_platform():
    os_ = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
    m = platform.machine().lower()
    arch = "arm64" if m in ("arm64", "aarch64") else "amd64"
    p = f"{os_}_{arch}"
    return p if p in PLATFORM_IDS else "linux_amd64"


def needed_providers(hcl):
    """Provider sources named in the Terraform's required_providers blocks, lower-cased, without the default registry host.
    (Only inside required_providers, so a module's `source = ...` is not mistaken for a provider.)"""
    out, text = set(), hcl or ""
    for m in REQ_BLOCK.finditer(text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        for s in SOURCE.findall(text[m.end():i]):
            s = s.strip().lower()
            out.add(s[len(DEFAULT_HOST):] if s.startswith(DEFAULT_HOST) else s)
    return out


def uses_modules(hcl):
    return bool(MODULE.search(hcl or ""))


def meta_file(offline_dir):
    return Path(offline_dir) / "meta.json"


def read_meta(offline_dir):
    try:
        m = json.loads(meta_file(offline_dir).read_text())
        return m if isinstance(m, dict) and isinstance(m.get("platforms"), list) else None
    except (OSError, ValueError):
        return None


def write_meta(offline_dir, platforms, hcl):
    meta_file(offline_dir).write_text(json.dumps({"platforms": list(platforms), "providers": sorted(needed_providers(hcl)),
                                                  "at": time.strftime("%Y-%m-%d %H:%M")}))


def folder_size(path):
    try:
        return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())
    except OSError:
        return 0


def check_ready(offline_dir, hcl):
    """Raise ValueError unless a prepared providers folder exists that covers the providers the Terraform needs now."""
    meta, prov = read_meta(offline_dir), Path(offline_dir) / "providers"
    if not meta or not prov.is_dir() or not any(f.is_file() for f in prov.rglob("*")):
        raise ValueError("The providers have not been downloaded yet. Choose Export > offline zip, then press Download providers.")
    missing = needed_providers(hcl) - set(meta.get("providers", []))
    if missing:
        raise ValueError("The Terraform now uses providers that are not in the offline folder (" + ", ".join(sorted(missing))
                         + "). Download the providers again.")
    return meta


def build_zip(offline_dir, pid, hcl, graph_json):
    """Write <offline_dir>/bundle.zip and return its path. Provider zips are stored, not compressed again."""
    d = Path(offline_dir)
    meta = check_ready(d, hcl)
    out, top = d / "bundle.zip", f"{pid}-offline"
    labels = dict(PLATFORMS)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        def add(name, data, exe=False):
            zi = zipfile.ZipInfo(f"{top}/{name}", time.localtime()[:6])
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = ((stat.S_IFREG | (0o755 if exe else 0o644)) & 0xFFFF) << 16
            z.writestr(zi, data)
        add("main.tf", hcl)
        add(f"{pid}.orca.json", graph_json)
        add("init-offline.sh", INIT_SH, exe=True)
        add("init-offline.bat", INIT_BAT.replace("\n", "\r\n"))
        add("README-OFFLINE.txt", README.format(pid=pid, when=meta.get("at", ""),
                                                platforms=", ".join(labels.get(p, p) for p in meta["platforms"])))
        lock = d / ".terraform.lock.hcl"
        if lock.is_file():
            add(".terraform.lock.hcl", lock.read_text())
        for f in sorted((d / "providers").rglob("*")):
            if f.is_file():
                z.write(f, f"{top}/providers/{f.relative_to(d / 'providers').as_posix()}",
                        zipfile.ZIP_STORED if f.suffix == ".zip" else zipfile.ZIP_DEFLATED)
    return out
