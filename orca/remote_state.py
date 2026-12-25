"""Optional S3 remote state, per project.

A project keeps its Terraform state in its own folder (local state) unless it is switched to S3. The S3 backend is
written with encryption on and S3 native locking (`use_lockfile = true`), which needs Terraform 1.10+ or OpenTofu 1.10+.
The bucket itself is never created here: Orcastrator shows the steps (a small Terraform file, or AWS CLI commands) for
a bucket with versioning, encryption and all public access blocked, and the person runs them.

Moving existing local state to S3 always backs it up first (tf/state-backups/<time>/, with SHA-256 checksums), then
runs `init -migrate-state` and checks that the same resources are in the new state.

Nothing here holds a secret: the backend block has a bucket, key, region and optional KMS key id. AWS credentials come
from the usual places (profile, environment, SSO), never from Orcastrator's files.
"""
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from .providers import aws_schema

MIN_VERSION = (1, 10, 0)            # S3 native locking (use_lockfile) arrived in Terraform 1.10 and OpenTofu 1.10
RECOMMENDED = {"terraform": "1.11", "tofu": "1.10"}
BUCKET_RE = re.compile(r"^(?!xn--)(?!.*\.\.)(?!\d+\.\d+\.\d+\.\d+$)[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]$")
KEY_RE = re.compile(r"^[A-Za-z0-9!_.*'()\-]+(/[A-Za-z0-9!_.*'()\-]+)*$")
KMS_RE = re.compile(r"^(arn:aws[a-z\-]*:kms:[a-z0-9\-]+:\d{12}:(key|alias)/[A-Za-z0-9/_\-]+|alias/[A-Za-z0-9/_\-]+|[0-9a-f\-]{36})$")
REGIONS = set(aws_schema.REGIONS)
STATE_FILES = ("terraform.tfstate", "terraform.tfstate.backup")
MARK = ".orca-backend.json"         # which backend tf/.terraform was last initialised for


def default_key(pid, env=""):
    return f"orcastrator/{pid}/{env + '/' if env else ''}terraform.tfstate"


def normalize(cfg, pid, region="us-east-1"):
    """Check a backend setting from the page and return the stored form. Raises ValueError with a plain message."""
    cfg = cfg if isinstance(cfg, dict) else {}
    kind = cfg.get("type", "local")
    if kind in ("", "local", None):
        return {"type": "local"}
    if kind != "s3":
        raise ValueError("State can be kept locally or in S3.")
    bucket = str(cfg.get("bucket") or "").strip()
    if not BUCKET_RE.match(bucket):
        raise ValueError("Bucket name: 3 to 63 characters, lowercase letters, digits, dots and hyphens, starting and ending "
                         "with a letter or digit.")
    key = str(cfg.get("key") or "").strip() or default_key(pid)
    if len(key) > 900 or not KEY_RE.match(key) or not key.endswith(".tfstate") or any(p in (".", "..") for p in key.split("/")):
        raise ValueError("State key: a path such as orcastrator/my-project/terraform.tfstate (letters, digits, / . _ - only, "
                         "ending in .tfstate).")
    reg = str(cfg.get("region") or region or "us-east-1").strip()
    if reg not in REGIONS:
        raise ValueError(f"Unknown AWS region '{reg}'.")
    kms = str(cfg.get("kms_key_id") or "").strip()
    if kms and not KMS_RE.match(kms):
        raise ValueError("KMS key: a key ARN, alias ARN, alias/name or key id (leave empty for S3's own encryption).")
    return {"type": "s3", "bucket": bucket, "key": key, "region": reg, "kms_key_id": kms,
            "encrypt": True, "use_lockfile": True}


def is_s3(settings):
    return (settings.get("backend") or {}).get("type") == "s3"


def backend_lines(cfg, key=None):
    """The lines of `backend "s3" { ... }` (inside the terraform block)."""
    body = [f'bucket       = "{cfg["bucket"]}"', f'key          = "{key or cfg["key"]}"', f'region       = "{cfg["region"]}"',
            "encrypt      = true", "use_lockfile = true"]
    if cfg.get("kms_key_id"):
        body.append(f'kms_key_id   = "{cfg["kms_key_id"]}"')
    return ['backend "s3" {'] + ["  " + l for l in body] + ["}"]


def fingerprint(cfg, key=None):
    """Identifies the backend a working folder was initialised for (no secrets: bucket/key/region only)."""
    if not cfg or cfg.get("type") != "s3":
        return "local"
    return f"s3://{cfg['bucket']}/{key or cfg['key']}@{cfg['region']}"


# ---- Terraform / OpenTofu version ------------------------------------------------------------------------------------

def parse_version(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def tool_info(binary):
    """{"binary", "name": terraform|tofu, "version": "1.9.5", "ok": bool, "need": "...", "note": "..."}"""
    if not binary:
        return {"binary": None, "name": None, "version": None, "ok": False,
                "note": "Terraform or OpenTofu is not installed. Remote state with S3 locking needs Terraform 1.10+ or OpenTofu 1.10+."}
    name = "tofu" if Path(binary).name.startswith("tofu") else "terraform"
    ver = None
    try:
        r = subprocess.run([binary, "version", "-json"], capture_output=True, text=True, timeout=20)
        try:
            ver = parse_version(json.loads(r.stdout).get("terraform_version", ""))
        except ValueError:
            ver = parse_version(r.stdout)
    except (OSError, subprocess.SubprocessError):
        pass
    return describe_tool(binary, name, ver)


def describe_tool(binary, name, ver):
    label = "OpenTofu" if name == "tofu" else "Terraform"
    out = {"binary": binary, "name": name, "label": label, "version": ".".join(map(str, ver)) if ver else None,
           "need": f"{label} 1.10 or newer"}
    if not ver:
        out.update(ok=False, note=f"Could not read the {label} version. S3 locking needs {label} 1.10 or newer.")
    elif ver < MIN_VERSION:
        out.update(ok=False, note=f"{label} {out['version']} is too old for S3 native locking (use_lockfile). "
                                  f"Install {label} {RECOMMENDED[name]} or newer, then try again.")
    else:
        out.update(ok=True, note=f"{label} {out['version']} supports S3 native locking.")
    return out


# ---- local state ----------------------------------------------------------------------------------------------------

def state_addresses(path):
    """Managed resource addresses in a local state file (names only, nothing from the attributes)."""
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []
    out = []
    for r in d.get("resources", []) if isinstance(d, dict) else []:
        if r.get("mode") != "managed":
            continue
        base = (r.get("module") + "." if r.get("module") else "") + f"{r.get('type')}.{r.get('name')}"
        for inst in r.get("instances") or [{}]:
            k = inst.get("index_key")
            out.append(base + ("" if k is None else f"[{json.dumps(k)}]"))
    return sorted(out)


def local_state(workdir):
    f = Path(workdir) / "terraform.tfstate"
    addrs = state_addresses(f) if f.is_file() else []
    return {"exists": f.is_file(), "resources": len(addrs)}


def backup(workdir, reason="manual"):
    """Copy the local state files to tf/state-backups/<time>/ with checksums. Returns the record (no state contents)."""
    workdir = Path(workdir)
    files = [workdir / n for n in STATE_FILES if (workdir / n).is_file()]
    if not files:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = workdir / "state-backups" / stamp
    i = 2
    while dest.exists():
        dest = workdir / "state-backups" / f"{stamp}-{i}"
        i += 1
    dest.mkdir(parents=True)
    rec = {"id": dest.name, "reason": reason, "time": int(time.time()), "files": {}}
    for f in files:
        shutil.copy2(f, dest / f.name)
        a, b = sha256(f), sha256(dest / f.name)
        if a != b:
            raise OSError(f"Backup of {f.name} does not match the original; nothing was changed.")
        rec["files"][f.name] = a
    rec["resources"] = len(state_addresses(dest / "terraform.tfstate")) if (dest / "terraform.tfstate").exists() else 0
    (dest / "backup.json").write_text(json.dumps(rec, indent=1))
    return rec


def backups(workdir):
    out = []
    root = Path(workdir) / "state-backups"
    for d in sorted(root.glob("*"), reverse=True) if root.is_dir() else []:
        try:
            out.append(json.loads((d / "backup.json").read_text()))
        except (OSError, ValueError):
            continue
    return out


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_mark(workdir):
    """The backend tf/ was last initialised for: Orcastrator's mark, else Terraform's own record in .terraform/."""
    try:
        return json.loads((Path(workdir) / MARK).read_text()).get("backend", "local")
    except (OSError, ValueError):
        pass
    try:
        be = json.loads((Path(workdir) / ".terraform" / "terraform.tfstate").read_text()).get("backend") or {}
    except (OSError, ValueError):
        return "local"                   # never initialised, or initialised without a backend: local state
    c = be.get("config") or {}
    if be.get("type") == "s3" and c.get("bucket"):
        return f"s3://{c['bucket']}/{c.get('key')}@{c.get('region')}"
    return "local" if be.get("type") in (None, "local") else f"{be.get('type')}://unknown"


def write_mark(workdir, fp):
    (Path(workdir) / MARK).write_text(json.dumps({"backend": fp, "time": int(time.time())}))


# ---- bucket setup and migration steps -------------------------------------------------------------------------------

def bucket_terraform(cfg):
    """A separate, one-off Terraform file that creates the state bucket. Orcastrator never runs it."""
    sse = ['sse_algorithm     = "aws:kms"', f'kms_master_key_id = "{cfg["kms_key_id"]}"'] if cfg.get("kms_key_id") \
        else ['sse_algorithm = "aws:kms"']
    return f'''# Creates the S3 bucket for Orcastrator's remote Terraform state. Run it once, by hand, from an empty folder:
#   terraform init && terraform apply
# It costs a few cents a month (a versioned bucket holding small files). Keep this file: it is how the bucket is managed.
terraform {{
  required_version = ">= 1.10"
  required_providers {{
    aws = {{
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }}
  }}
}}

provider "aws" {{
  region = "{cfg["region"]}"
}}

resource "aws_s3_bucket" "state" {{
  bucket = "{cfg["bucket"]}"

  lifecycle {{
    prevent_destroy = true   # the state of every project lives here
  }}
}}

resource "aws_s3_bucket_versioning" "state" {{
  bucket = aws_s3_bucket.state.id
  versioning_configuration {{
    status = "Enabled"       # every write keeps the previous version, so a bad state can be rolled back
  }}
}}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {{
  bucket = aws_s3_bucket.state.id
  rule {{
    apply_server_side_encryption_by_default {{
      {(chr(10) + "      ").join(sse)}
    }}
    bucket_key_enabled = true
  }}
}}

resource "aws_s3_bucket_public_access_block" "state" {{
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}}

resource "aws_s3_bucket_ownership_controls" "state" {{
  bucket = aws_s3_bucket.state.id
  rule {{
    object_ownership = "BucketOwnerEnforced"
  }}
}}

resource "aws_s3_bucket_policy" "state" {{
  bucket = aws_s3_bucket.state.id
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.state.arn, "${{aws_s3_bucket.state.arn}}/*"]
      Condition = {{ Bool = {{ "aws:SecureTransport" = "false" }} }}
    }}]
  }})
  depends_on = [aws_s3_bucket_public_access_block.state]
}}

resource "aws_s3_bucket_lifecycle_configuration" "state" {{
  bucket = aws_s3_bucket.state.id
  rule {{
    id     = "old-state-versions"
    status = "Enabled"
    filter {{}}
    noncurrent_version_expiration {{
      noncurrent_days = 90   # keep old versions for 90 days
    }}
  }}
}}
'''


def bucket_cli(cfg):
    """The same bucket with the AWS CLI: a list of (what it does, command)."""
    b, r = cfg["bucket"], cfg["region"]
    create = f"aws s3api create-bucket --bucket {b} --region {r}" + \
        ("" if r == "us-east-1" else f" --create-bucket-configuration LocationConstraint={r}")
    enc = {"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", **(
        {"KMSMasterKeyID": cfg["kms_key_id"]} if cfg.get("kms_key_id") else {})}, "BucketKeyEnabled": True}]}
    policy = {"Version": "2012-10-17", "Statement": [{"Sid": "DenyInsecureTransport", "Effect": "Deny", "Principal": "*",
                                                     "Action": "s3:*", "Resource": [f"arn:aws:s3:::{b}", f"arn:aws:s3:::{b}/*"],
                                                     "Condition": {"Bool": {"aws:SecureTransport": "false"}}}]}
    return [
        ("Create the bucket", create),
        ("Turn on versioning", f"aws s3api put-bucket-versioning --bucket {b} --versioning-configuration Status=Enabled"),
        ("Encrypt everything in it", f"aws s3api put-bucket-encryption --bucket {b} --server-side-encryption-configuration '{json.dumps(enc)}'"),
        ("Block all public access", f"aws s3api put-public-access-block --bucket {b} --public-access-block-configuration "
                                    "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"),
        ("Turn off ACLs (bucket owner owns every object)", f"aws s3api put-bucket-ownership-controls --bucket {b} "
                                                           "--ownership-controls 'Rules=[{ObjectOwnership=BucketOwnerEnforced}]'"),
        ("Refuse unencrypted connections", f"aws s3api put-bucket-policy --bucket {b} --policy '{json.dumps(policy)}'"),
    ]


def iam_policy(cfg, write=True):
    """Least-privilege access to this project's state object and its lock file (for a person or a CI role)."""
    b, key = cfg["bucket"], cfg["key"]
    acts = ["s3:GetObject"] + (["s3:PutObject", "s3:DeleteObject"] if write else [])
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": f"arn:aws:s3:::{b}",
         "Condition": {"StringLike": {"s3:prefix": [key, key + ".tflock"]}}},
        {"Effect": "Allow", "Action": acts, "Resource": [f"arn:aws:s3:::{b}/{key}", f"arn:aws:s3:::{b}/{key}.tflock"]},
    ] + ([{"Effect": "Allow", "Action": ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey"], "Resource": cfg["kms_key_id"]}]
         if cfg.get("kms_key_id", "").startswith("arn:") else [])}


def migrate_steps(cfg, tool="terraform"):
    return [
        "Create the bucket once (the Terraform file or the AWS CLI commands above). Orcastrator never creates it.",
        "Choose S3 here, fill in the bucket and save.",
        "Press Migrate state. Orcastrator first copies your local state to tf/state-backups/<time>/ and checks the copy, "
        f"then runs `{tool} init -migrate-state` and checks that the same resources are in S3.",
        "Run Plan: it should say there is nothing to change. If anything looks wrong, the backup is in tf/state-backups/.",
    ]


def manual_commands(cfg, tool="terraform"):
    return [
        "cd ~/.orcastrator/projects/<project>/tf",
        "mkdir -p state-backups/manual && cp terraform.tfstate* state-backups/manual/",
        f"{tool} init -migrate-state",
        f"{tool} plan    # expect: No changes",
    ]


def describe(settings, pid, workdir, binary):
    """Everything the State card shows. Never includes state contents."""
    cfg = settings.get("backend") or {"type": "local"}
    info = tool_info(binary)
    out = {"config": cfg, "tool": info, "local": local_state(workdir), "backups": backups(workdir),
           "initialised_for": read_mark(workdir), "wanted": fingerprint(cfg)}
    if cfg.get("type") == "s3":
        tool = info.get("name") or "terraform"
        out.update(setup_terraform=bucket_terraform(cfg), setup_cli=[{"what": w, "cmd": c} for w, c in bucket_cli(cfg)],
                   steps=migrate_steps(cfg, tool), manual=manual_commands(cfg, tool), iam_policy=iam_policy(cfg),
                   needs_migration=out["local"]["resources"] > 0 and out["initialised_for"] != out["wanted"])
    return out
