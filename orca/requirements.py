"""What Orcastrator needs on this computer, and how to get what is missing.

report() looks at the system (it never installs anything) and returns one entry per tool with
found / not found, a version or the reason it failed, which features need it, and install
commands for the detected operating system. The Requirements page shows it, and the places in
the app that say "X isn't installed" link to it.
"""
import os
import platform
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# ---- operating system ---------------------------------------------------------------------------
FAMILIES = {
    "debian": ("Debian, Ubuntu, Kali, Mint", {"debian", "ubuntu", "kali", "linuxmint", "pop", "raspbian", "parrot", "elementary", "zorin"}),
    "fedora": ("Fedora, RHEL, CentOS, Rocky, Alma", {"fedora", "rhel", "centos", "rocky", "almalinux", "amzn", "ol"}),
    "arch": ("Arch, Manjaro, EndeavourOS", {"arch", "manjaro", "endeavouros", "garuda", "cachyos"}),
    "macos": ("macOS (Homebrew)", set()),
    "windows": ("Windows (winget)", set()),
}


def parse_os_release(text):
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def family_of(os_release):
    """'debian' | 'fedora' | 'arch' for the ID / ID_LIKE of an os-release file; 'linux' when unknown."""
    ids = [os_release.get("ID", "").lower()] + os_release.get("ID_LIKE", "").lower().split()
    for fam, (_, names) in FAMILIES.items():
        if any(i in names for i in ids if i):
            return fam
    return "linux"


def detect_system():
    s = platform.system()
    if s == "Darwin":
        return {"family": "macos", "name": "macOS"}
    if s == "Windows":
        return {"family": "windows", "name": "Windows"}
    try:
        rel = parse_os_release(Path("/etc/os-release").read_text())
    except OSError:
        rel = {}
    return {"family": family_of(rel), "name": rel.get("PRETTY_NAME") or rel.get("NAME") or s or "Linux"}


# ---- running things ------------------------------------------------------------------------------
def _run(cmd, timeout=10):
    """(returncode, text) with stdout and stderr joined. returncode is None if it could not run."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "timed out"
    except OSError as e:
        return None, e.strerror or str(e)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def _line(text, last=False):
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return (lines[-1] if last else lines[0]) if lines else ""


# ---- the individual checks: each returns (found, version, detail) -------------------------------
def c_python(panel):
    v = sys.version.split()[0]
    if sys.version_info >= (3, 10):
        return True, v, ""
    return False, v, "Orcastrator itself runs on 3.9, but Orca (the Docker panel) needs Python 3.10 or newer."


def c_venv(panel):
    py = panel.python() if panel else None
    if py and Path(py).exists():
        return True, "", "Orca's environment already exists, so this is not needed again."
    rc, out = _run([sys.executable, "-m", "ensurepip", "--version"])
    if rc == 0:
        return True, _line(out), ""
    return False, "", "Python cannot create a virtual environment here (ensurepip is missing). Orca's setup needs it."


def c_terraform(panel):
    b = shutil.which("terraform") or shutil.which("tofu")
    if not b:
        return False, "", "Neither terraform nor tofu (OpenTofu) is on your PATH."
    rc, out = _run([b, "version"], 15)
    return True, _line(out) or os.path.basename(b), ""


def c_ssh(panel):
    missing = [t for t in ("ssh", "ssh-keygen") if not shutil.which(t)]
    if missing:
        return False, "", "Not found: " + ", ".join(missing) + "."
    rc, out = _run(["ssh", "-V"])
    return True, _line(out), ""


def c_git(panel):
    if not shutil.which("git"):
        return False, "", "git is not on your PATH."
    rc, out = _run(["git", "--version"])
    return True, _line(out), ""


def c_docker(panel):
    if not shutil.which("docker"):
        return False, "", "The docker command is not on your PATH."
    rc, out = _run(["docker", "--version"])
    return True, _line(out), ""


def c_docker_access(panel):
    if not shutil.which("docker"):
        return False, "", "Install Docker first."
    rc, out = _run(["docker", "info", "--format", "{{.ServerVersion}}"], 15)
    if rc == 0 and out:
        return True, "engine " + _line(out), ""
    low = out.lower()
    if "permission denied" in low:
        return False, "", "Docker is running, but your user is not allowed to use it (permission denied)."
    if "cannot connect" in low or "is the docker daemon running" in low or "no such file" in low:
        return False, "", "Docker is installed but its engine is not running."
    return False, "", _line(out, True) or "Could not talk to the Docker engine."


def c_compose(panel):
    if not shutil.which("docker"):
        return False, "", "Install Docker first. Orca needs the docker compose plugin."
    rc, out = _run(["docker", "compose", "version"])
    if rc == 0:
        return True, _line(out), ""
    return False, "", "The docker compose plugin was not found. The old standalone docker-compose (with a hyphen) does not count."


def c_aws(panel):
    if not shutil.which("aws"):
        return False, "", "The AWS CLI is not on your PATH."
    rc, out = _run(["aws", "--version"])
    return True, _line(out), ""


def c_orca_pkgs(panel):
    if panel is None:
        return False, "", ""
    try:
        ok = panel.ready()
    except Exception:  # noqa: BLE001
        ok = False
    if ok:
        return True, "", "Installed in Orca's private environment."
    return False, "", "Installed for you the first time you open Orca and press Set up Orca."


# ---- install commands ---------------------------------------------------------------------------
COMPOSE_MANUAL = [
    "mkdir -p ~/.docker/cli-plugins",
    "curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$(uname -m) -o ~/.docker/cli-plugins/docker-compose",
    "chmod +x ~/.docker/cli-plugins/docker-compose",
    "docker compose version",
]
DOCKER_ACCESS_LINUX = ["sudo systemctl enable --now docker", "sudo usermod -aG docker $USER", "# then log out and back in"]

# id -> name, level, needed_for, check, and install info
ITEMS = [
    dict(id="python", name="Python 3.10 or newer", level="feature", needed=["Orca"], check=c_python,
         links=[("Download Python", "https://www.python.org/downloads/")],
         commands={"debian": ["sudo apt install python3"], "fedora": ["sudo dnf install python3"], "arch": ["sudo pacman -S python"],
                   "macos": ["brew install python"], "windows": ["winget install Python.Python.3.12"]}),
    dict(id="python-venv", name="Python virtual environments (venv)", level="feature", needed=["Orca setup"], check=c_venv,
         commands={"debian": ["sudo apt install python3-venv"]},
         note="On Fedora, Arch, macOS and Windows this comes with Python."),
    dict(id="terraform", name="Terraform (or OpenTofu)", level="feature", needed=["AWS: Run tab (init, plan, apply)", "Offline export"], check=c_terraform,
         commands={"arch": ["sudo pacman -S opentofu"], "macos": ["brew tap hashicorp/tap", "brew install hashicorp/tap/terraform"],
                   "windows": ["winget install Hashicorp.Terraform"]},
         note="Not needed to design or export. Debian, Ubuntu, Kali and Fedora do not carry Terraform in their own repositories: use HashiCorp's instructions or OpenTofu.",
         links=[("Install Terraform", "https://developer.hashicorp.com/terraform/install"), ("Install OpenTofu", "https://opentofu.org/docs/intro/install/")]),
    dict(id="ssh", name="OpenSSH client (ssh and ssh-keygen)", level="feature", needed=["Servers", "Orca on remote servers"], check=c_ssh,
         commands={"debian": ["sudo apt install openssh-client"], "fedora": ["sudo dnf install openssh-clients"], "arch": ["sudo pacman -S openssh"],
                   "windows": ["# Settings > Apps > Optional features > add OpenSSH Client"]},
         note="macOS includes it."),
    dict(id="git", name="Git", level="feature", needed=["Loom"], check=c_git,
         commands={"debian": ["sudo apt install git"], "fedora": ["sudo dnf install git"], "arch": ["sudo pacman -S git"],
                   "macos": ["brew install git"], "windows": ["winget install Git.Git"]},
         links=[("Git downloads", "https://git-scm.com/downloads")]),
    dict(id="docker", name="Docker", level="feature", needed=["Orca", "Loom: Docker projects"], check=c_docker,
         commands={"debian": ["sudo apt update", "sudo apt install docker.io", "sudo systemctl enable --now docker"],
                   "fedora": ["sudo dnf install moby-engine", "sudo systemctl enable --now docker"],
                   "arch": ["sudo pacman -S docker", "sudo systemctl enable --now docker"],
                   "macos": ["brew install --cask docker"], "windows": ["winget install Docker.DockerDesktop"]},
         links=[("Docker install guide", "https://docs.docker.com/engine/install/")]),
    dict(id="docker-access", name="Permission to use Docker", level="feature", needed=["Orca"], check=c_docker_access,
         commands={"debian": DOCKER_ACCESS_LINUX, "fedora": DOCKER_ACCESS_LINUX, "arch": DOCKER_ACCESS_LINUX, "linux": DOCKER_ACCESS_LINUX,
                   "macos": ["# Open Docker Desktop and wait until it says it is running"], "windows": ["# Open Docker Desktop and wait until it says it is running"]},
         note="Start Orcastrator again after you log back in, so it picks up the new group."),
    dict(id="docker-compose", name="Docker Compose plugin (docker compose)", level="feature", needed=["Orca: Stacks"], check=c_compose,
         commands={"debian": ["sudo apt update", "sudo apt install docker-compose-plugin || sudo apt install docker-compose-v2"],
                   "fedora": ["sudo dnf install docker-compose-plugin"], "arch": ["sudo pacman -S docker-compose"],
                   "macos": ["brew install --cask docker"], "windows": ["winget install Docker.DockerDesktop"]},
         manual=COMPOSE_MANUAL,
         note="If your system says the package is not available, use the manual install. It goes in your own home folder and needs no sudo. Docker Desktop already includes Compose.",
         links=[("Compose install guide", "https://docs.docker.com/compose/install/")]),
    dict(id="aws-cli", name="AWS CLI", level="optional", needed=["AWS check (sign-in test)"], check=c_aws,
         commands={"macos": ["brew install awscli"], "windows": ["winget install Amazon.AWSCLI"], "arch": ["sudo pacman -S aws-cli-v2"]},
         note="Optional. Terraform can also use environment variables or an SSO profile.",
         links=[("Install the AWS CLI", "https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html")]),
    dict(id="orca-packages", name="Orca's Python packages", level="auto", needed=["Orca"], check=c_orca_pkgs,
         note="Orcastrator does this one itself, into a private environment under ~/.orcastrator. Nothing else on your system is touched.",
         action={"label": "Open Orca setup", "go": "orca"}),
]


def _install_info(item, fam):
    cmds = item.get("commands", {})
    return {"commands": cmds.get(fam, []), "other": {k: v for k, v in cmds.items() if k != fam},
            "manual": item.get("manual"), "note": item.get("note"),
            "links": [{"label": a, "url": b} for a, b in item.get("links", [])]}


def report(panel=None):
    system = detect_system()
    fam = system["family"]

    def one(item):
        try:
            found, version, detail = item["check"](panel)
        except Exception as e:  # noqa: BLE001  a broken check must not break the page
            found, version, detail = False, "", f"Could not check: {e}"
        return {"id": item["id"], "name": item["name"], "level": item["level"], "needed_for": item["needed"],
                "found": bool(found), "version": version, "detail": detail,
                "install": _install_info(item, fam), "action": item.get("action")}

    with ThreadPoolExecutor(max_workers=len(ITEMS)) as pool:
        items = list(pool.map(one, ITEMS))
    miss = [i for i in items if not i["found"]]
    return {"system": {**system, "label": FAMILIES.get(fam, (system["name"],))[0],
                       "labels": {k: v[0] for k, v in FAMILIES.items()}},
            "items": items,
            "summary": {"total": len(items), "found": len(items) - len(miss),
                        "missing_features": sum(1 for i in miss if i["level"] == "feature"),
                        "missing_optional": sum(1 for i in miss if i["level"] == "optional")}}