#!/usr/bin/env python3
"""Update Orcastrator's copy of Loom from a Loom checkout: the core (orca/loom_core.py) and the page (static/loom/index.html).

    python3 tools/update_loom_core.py ../loom          # copy it and record where it came from
    python3 tools/update_loom_core.py ../loom --check  # only say whether the copy is current (exit 1 if not)

Neither copy is edited by hand. The core is configured from orca/loom.py. The page is Loom's index.html with three
tags added (PAGE_TAGS below): Orcastrator's bridge scripts and stylesheet in static/loom/, which adapt it from outside.
orca/loom_core.json records the Loom version (CORE_VERSION), the Loom commit and SHA-256 hashes of both copies, and a
test checks the files still match.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "orca" / "loom_core.py"
PAGE = ROOT / "static" / "loom" / "index.html"
META = ROOT / "orca" / "loom_core.json"

# (anchor in Loom's index.html, text put in front of it). Each anchor must appear exactly once.
PAGE_TAGS = [
    ("</head>", '<meta name="referrer" content="no-referrer">\n<link rel="stylesheet" href="/static/loom/orca.css">\n'),
    ("<script>\nconst $=s=>document.querySelector(s)", '<script src="/static/loom/orca-pre.js"></script>\n'),
    ("</body>", '<script src="/static/loom/orca.js"></script>\n'),
]


def build_page(src_html):
    """Loom's page with Orcastrator's bridge added. Fails loudly if Loom's page changed shape."""
    out = src_html
    for anchor, tag in PAGE_TAGS:
        if out.count(anchor) != 1:
            raise SystemExit(f"Loom's index.html no longer has exactly one {anchor!r}; update PAGE_TAGS in {__file__}.")
        out = out.replace(anchor, tag + anchor)
    return out.replace("<title>Loom</title>", "<title>Loom · Orcastrator</title>", 1)


def sha256(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def core_version(p):
    m = re.search(r'^CORE_VERSION = "([^"]+)"', p.read_text(), re.M)
    if not m:
        raise SystemExit(f"{p} has no CORE_VERSION: is it Loom's loom_core.py?")
    return m.group(1)


def git(loom, *args):
    try:
        return subprocess.run(["git", *args], cwd=loom, capture_output=True, text=True, timeout=20).stdout.strip()
    except OSError:
        return ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("loom", help="path to a Loom checkout (the folder with loom_core.py)")
    ap.add_argument("--check", action="store_true", help="only compare, change nothing")
    a = ap.parse_args(argv)
    src = Path(a.loom).expanduser().resolve() / "loom_core.py"
    if not src.is_file():
        raise SystemExit(f"No loom_core.py in {src.parent}. Point this at your Loom folder.")
    page_src = src.parent / "index.html"
    if not page_src.is_file():
        raise SystemExit(f"No index.html in {src.parent}.")
    page = build_page(page_src.read_text(encoding="utf-8"))
    new, old = core_version(src), json.loads(META.read_text()) if META.is_file() else {}
    same = DEST.is_file() and sha256(src) == sha256(DEST) and PAGE.is_file() and PAGE.read_text(encoding="utf-8") == page
    if a.check:
        print(f"Orcastrator has Loom core {old.get('core_version', '?')}; {src} is {new}: "
              + ("up to date." if same else "different, run without --check to update."))
        return 0 if same else 1
    if same:
        print(f"Already up to date (Loom core {new}).")
        return 0
    shutil.copyfile(src, DEST)
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(page, encoding="utf-8")
    meta = {"core_version": new, "loom_commit": git(src.parent, "rev-parse", "HEAD") or "unknown",
            "loom_branch": git(src.parent, "rev-parse", "--abbrev-ref", "HEAD") or "unknown",
            "sha256": sha256(DEST), "page_sha256": sha256(PAGE), "updated": time.strftime("%Y-%m-%d")}
    META.write_text(json.dumps(meta, indent=2) + "\n")
    print(f"Updated orca/loom_core.py and static/loom/index.html: Loom core {old.get('core_version', 'none')} -> {new} (commit {meta['loom_commit'][:10]}).")
    print("Now run the tests:  python3 -m unittest discover -s tests")
    return 0


if __name__ == "__main__":
    sys.exit(main())
