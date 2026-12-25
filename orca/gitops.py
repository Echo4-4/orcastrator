"""Git-based changes: link a project to a GitHub repo, propose a change as a pull request, and generate the workflow that
checks, plans and applies it.

- Propose change: in a separate git worktree (your checkout is never touched) Orcastrator creates a branch from the
  repo's base branch, writes the project's Terraform, its diagram and the workflow, commits, pushes and opens a pull
  request through Loom's GitHub login.
- The workflow (.github/workflows/orcastrator-<project>.yml): format, validate (no AWS access) on every pull request;
  a plan with a read-only AWS role for pull requests from the repo itself (never from forks), with sensitive values
  removed; after merge, a new plan with a separate apply role, compared with the reviewed plan, and apply only if they
  match. AWS access is GitHub OIDC: no AWS keys are stored anywhere.
- Orcastrator reads back the pull requests, their checks and plans, and links each commit on the base branch to the
  run that deployed it.

Uses loom_core (Orcastrator's copy of Loom's core) for git and the GitHub API.
"""
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import loom_core as core

CI_SOURCE = Path(__file__).resolve().parent / "ci" / "ci.py"
TF_VERSION = "1.11.4"                          # pinned in the workflow; S3 native locking needs 1.10+
ARN_ROLE = re.compile(r"^arn:aws[a-z\-]*:iam::\d{12}:role/[A-Za-z0-9+=,.@_\-/]{1,512}$")
DIR_RE = re.compile(r"^[A-Za-z0-9._\-]+(/[A-Za-z0-9._\-]+)*$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._\-/]{1,100}$")
ENV_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")
ACTIONS = {                                    # third-party actions the workflow uses (pin to a commit SHA if you prefer)
    "checkout": "actions/checkout@v4", "setup_tf": "hashicorp/setup-terraform@v3",
    "aws": "aws-actions/configure-aws-credentials@v4", "upload": "actions/upload-artifact@v4",
    "download": "actions/download-artifact@v4",
}


class GitOpsError(Exception):
    """A refusal with a plain message (shown in the page)."""


# ---- linking ------------------------------------------------------------------------------------------------------

def normalize(cfg, pid):
    """Check the Git settings of a project. Raises ValueError with a plain message."""
    cfg = cfg if isinstance(cfg, dict) else {}
    repo = str(cfg.get("repo") or "").strip().removeprefix("https://github.com/").removesuffix(".git").strip("/")
    if not repo:
        return {}
    if not core.valid_repo(repo):
        raise ValueError("Repository: owner/name, such as acme/infrastructure.")
    clone = str(cfg.get("clone") or "").strip()
    base = str(cfg.get("base") or "main").strip()
    if not BRANCH_RE.match(base) or ".." in base or base.startswith(("-", "/")):
        raise ValueError("Base branch: a branch name such as main.")
    folder = str(cfg.get("dir") or f"infra/{pid}").strip().strip("/")
    if not DIR_RE.match(folder) or any(p in (".", "..") for p in folder.split("/")) or folder.startswith(".github"):
        raise ValueError("Folder: a path inside the repo such as infra/my-project.")
    out = {"repo": repo, "clone": clone, "base": base, "dir": folder,
           "plan_role": str(cfg.get("plan_role") or "").strip(), "apply_role": str(cfg.get("apply_role") or "").strip()}
    for k, label in (("plan_role", "Plan role"), ("apply_role", "Apply role")):
        if out[k] and not ARN_ROLE.match(out[k]):
            raise ValueError(f"{label}: an IAM role ARN such as arn:aws:iam::123456789012:role/orcastrator-plan.")
    if out["plan_role"] and out["plan_role"] == out["apply_role"]:
        raise ValueError("Use two different roles: a read-only one for plans and a separate one for apply.")
    return out


def check_clone(cfg):
    """The local clone must exist and point at the linked repo."""
    if not cfg.get("clone"):
        raise GitOpsError("Choose the folder of your local clone of " + cfg["repo"] + " (or clone it from the Loom page).")
    p = Path(cfg["clone"]).expanduser()
    if not (p / ".git").exists():
        raise GitOpsError(f"{p} is not a git repository. Clone {cfg['repo']} there first.")
    try:
        origin = core.origin_repo(str(p))
    except core.LoomError as e:
        raise GitOpsError(str(e.detail))
    if origin.lower() != cfg["repo"].lower():
        raise GitOpsError(f"The clone at {p} belongs to {origin}, not {cfg['repo']}.")
    return p


# ---- files written into the repo ----------------------------------------------------------------------------------

def yq(s):
    """A YAML double-quoted scalar."""
    return json.dumps(str(s), ensure_ascii=False)


def workflow_name(pid):
    return f"orcastrator-{pid}.yml"


def artifact_name(pid, env=""):
    return f"orcastrator-plan-{pid}" + (f"-{env}" if env else "")


def workflow(g, cfg, envs=None):
    """The GitHub Actions workflow for one project.
    envs: None for one target (the `production` GitHub environment), or the environment names (dev, staging, production):
    then dev is applied after merge, and a commit is promoted to staging or production with "Run workflow"."""
    pid, st = g["project"]["id"], g["settings"]
    region = st.get("region", "us-east-1")
    d, base = cfg["dir"], cfg["base"]
    remote = (st.get("backend") or {}).get("type") == "s3"
    paths = [f"{d}/**", f".github/workflows/{workflow_name(pid)}", ".orcastrator/**"]
    plan_role, apply_role = cfg.get("plan_role") or "", cfg.get("apply_role") or ""
    can_plan, can_apply = bool(plan_role) and remote, bool(apply_role) and remote
    first = envs[0] if envs else ""
    L = [f"# Generated by Orcastrator {_ver()} for the project \"{pid}\". Change it in Orcastrator (Delivery tab),",
         "# which rewrites it on the next \"Propose change\". AWS access is GitHub OIDC: no AWS keys are stored.",
         f"name: {yq('Orcastrator · ' + g['project'].get('name', pid))}", "",
         "on:",
         "  pull_request:",
         f"    branches: [{yq(base)}]",
         f"    paths: [{', '.join(yq(p) for p in paths)}]",
         "  push:",
         f"    branches: [{yq(base)}]",
         f"    paths: [{', '.join(yq(p) for p in paths)}]"]
    if envs and can_apply:
        later = [e for e in envs if e != first]
        L += ["  workflow_dispatch:",
              "    inputs:",
              "      environment:",
              "        description: Promote to",
              "        type: choice",
              f"        options: [{', '.join(yq(e) for e in later)}]",
              "      sha:",
              f"        description: Full commit SHA that runs in the environment before it",
              "        required: true",
              "        type: string"]
    L += ["",
          "permissions:",
          "  contents: read",
          "",
          "concurrency:",
          f"  group: orcastrator-{pid}-${{{{ github.event_name == 'pull_request' && github.ref || 'deploy' }}}}",
          "  cancel-in-progress: false",
          "",
          "env:",
          "  TF_IN_AUTOMATION: \"1\"",
          "  TF_INPUT: \"0\"",
          f"  ORCA_DIR: {yq(d)}",
          f"  TF_DIR: {yq(d + '/envs/' + first if envs else d)}",
          f"  AWS_REGION: {yq(region)}",
          "",
          "jobs:"]
    L += _job_check(pid, g, envs)
    if can_plan:
        L += _job_plan(pid, plan_role, first)
    if can_apply:
        L += _job_apply(pid, _env_role(st, first, apply_role) if envs else apply_role, base, first or "production")
    if envs and can_apply and can_plan:
        L += _jobs_promote(pid, st, envs, plan_role, apply_role, d)
    notes = []
    if not remote:
        notes.append("Plan and apply are off: the project's state is on one computer. Switch it to S3 on the Delivery tab.")
    if remote and not plan_role:
        notes.append("Plan is off: set the read-only plan role on the Delivery tab.")
    if remote and not apply_role:
        notes.append("Apply is off: set the apply role on the Delivery tab.")
    if notes:
        L = L[:2] + ["# " + n for n in notes] + L[2:]
    return "\n".join(L) + "\n"


def _env_role(st, env, default):
    return (((st.get("environments") or {}).get("items") or {}).get(env) or {}).get("apply_role") or default


def _steps_setup(role=None, session="", ref=None):
    s = ["    steps:",
         f"      - uses: {ACTIONS['checkout']}",
         "        with:",
         "          persist-credentials: false"]
    if ref:
        s.append(f"          ref: {ref}")
    s += [f"      - uses: {ACTIONS['setup_tf']}",
          "        with:",
          f"          terraform_version: {yq(TF_VERSION)}",
          "          terraform_wrapper: false"]
    if role:
        s += [f"      - name: AWS credentials (OIDC, {session} role)",
              f"        uses: {ACTIONS['aws']}",
              "        with:",
              f"          role-to-assume: {role if role.startswith('${{') else yq(role)}",
              f"          role-session-name: orcastrator-{session}-${{{{ github.run_id }}}}",
              "          aws-region: ${{ env.AWS_REGION }}"]
    return s


def _job_check(pid, g=None, envs=None):
    validate = (["          for dir in envs/*/; do",
                 "            echo \"== $dir\"",
                 "            (cd \"$dir\" && terraform init -backend=false -no-color && terraform validate -no-color)",
                 "          done"] if envs else
                ["          terraform init -backend=false -no-color",
                 "          terraform validate -no-color"])
    return ["  check:",
            "    name: Format and validate (no AWS access)",
            "    if: github.event_name != 'workflow_dispatch'",
            "    runs-on: ubuntu-latest",
            "    permissions:",
            "      contents: read",
            *_steps_setup(),
            "      - name: terraform fmt",
            "        working-directory: ${{ env.ORCA_DIR }}",
            "        run: terraform fmt -check -diff -recursive -no-color",
            "      - name: terraform validate",
            "        working-directory: ${{ env.ORCA_DIR }}",
            "        run: |",
            *validate,
            *(_scanner_steps(g) if g else []),
            ""]


def _plan_steps(pid, lock=True):
    """Plan, remove sensitive values (the raw plan never leaves the runner), summary."""
    return ["      - name: terraform plan",
            "        working-directory: ${{ env.TF_DIR }}",
            "        run: |",
            "          terraform init -no-color",
            f"          terraform plan {'' if lock else '-lock=false '}-out=tfplan -no-color > /dev/null",
            "      - name: Remove sensitive values from the plan",
            "        working-directory: ${{ env.TF_DIR }}",
            "        run: |",
            "          terraform show -json tfplan > plan.raw.json",
            "          python3 \"$GITHUB_WORKSPACE/.orcastrator/ci.py\" redact plan.raw.json plan.json",
            "          rm -f plan.raw.json",
            f"          python3 \"$GITHUB_WORKSPACE/.orcastrator/ci.py\" summary plan.json {yq(pid)} \"$GITHUB_WORKSPACE/$ORCA_DIR\" > plan.md",
            "          cat plan.md >> \"$GITHUB_STEP_SUMMARY\""]


def _policy_step():
    return ["      - name: Project policy (blocked findings fail this job)",
            "        working-directory: ${{ env.TF_DIR }}",
            "        run: python3 \"$GITHUB_WORKSPACE/.orcastrator/ci.py\" policy \"$GITHUB_WORKSPACE/$ORCA_DIR\" plan.json"]


def _upload(name):
    return [f"      - uses: {ACTIONS['upload']}",
            "        with:",
            f"          name: {name}",
            "          path: |",
            "            ${{ env.TF_DIR }}/plan.json",
            "            ${{ env.TF_DIR }}/plan.sha256",
            "            ${{ env.TF_DIR }}/plan.md",
            "          retention-days: 30"]


CHECKOV_VERSION = "3.2.334"
TRIVY_IMAGE = "aquasec/trivy:0.58.1"


def _scanner_steps(g):
    """Checkov / Trivy in the check job, at the project's level for each (off, warn, block). No AWS access."""
    from . import policy
    lv, s = policy.scanner_levels(g["settings"].get("policy")), []
    if lv["checkov"] != "off":
        s += ["      - name: Checkov" + (" (warnings only)" if lv["checkov"] == "warn" else ""),
              "        working-directory: ${{ env.ORCA_DIR }}",
              "        run: |",
              f"          python3 -m pip install --quiet --user checkov=={CHECKOV_VERSION}",
              "          ~/.local/bin/checkov -d . --framework terraform --quiet --compact" + (" --soft-fail" if lv["checkov"] == "warn" else "")]
    if lv["trivy"] != "off":
        s += ["      - name: Trivy" + (" (warnings only)" if lv["trivy"] == "warn" else ""),
              "        working-directory: ${{ env.ORCA_DIR }}",
              f"        run: docker run --rm -v \"$PWD:/src:ro\" {TRIVY_IMAGE} config --exit-code {1 if lv['trivy'] == 'block' else 0} /src"]
    return s


def _job_plan(pid, role, env=""):
    art = artifact_name(pid, env)
    return ["  plan:",
            "    name: Plan" + (f" {env}" if env else "") + " (read-only role)",
            "    needs: check",
            "    # Only pull requests from this repository get AWS access, never pull requests from forks.",
            "    if: github.event_name == 'pull_request' && github.event.pull_request.head.repo.full_name == github.repository",
            "    runs-on: ubuntu-latest",
            "    permissions:",
            "      contents: read",
            "      id-token: write",
            "      pull-requests: write",
            *_steps_setup(role, "plan"),
            *_plan_steps(pid, lock=False),
            "          rm -f tfplan",
            *_upload(art),
            "      - name: Post the plan on the pull request",
            "        working-directory: ${{ env.TF_DIR }}",
            "        env:",
            "          GH_TOKEN: ${{ github.token }}",
            "          PR: ${{ github.event.pull_request.number }}",
            "        run: gh pr comment \"$PR\" --edit-last --body-file plan.md || gh pr comment \"$PR\" --body-file plan.md",
            *_policy_step(),
            ""]


def _job_apply(pid, role, base, env="production"):
    art = artifact_name(pid, "" if env == "production" else env)
    return ["  apply:",
            f"    name: Apply {env} after merge (plan again, compare, apply)",
            "    needs: check",
            f"    if: github.event_name == 'push' && github.ref == 'refs/heads/{base}'",
            "    runs-on: ubuntu-latest",
            f"    environment: {yq(env)}",
            "    permissions:",
            "      contents: read",
            "      id-token: write",
            "      actions: read",
            "      pull-requests: read",
            *_steps_setup(role, "apply"),
            *_plan_steps(pid, lock=True),
            *_policy_step(),
            "      - name: Find the plan that was reviewed in the pull request",
            "        env:",
            "          GH_TOKEN: ${{ github.token }}",
            f"        run: python3 .orcastrator/ci.py reviewed-plan {yq(workflow_name(pid))} {yq(art)} reviewed",
            "      - name: Stop if the plan differs from the reviewed one",
            "        run: python3 .orcastrator/ci.py compare reviewed/plan.sha256 \"$TF_DIR/plan.json\"",
            "      - name: terraform apply",
            "        working-directory: ${{ env.TF_DIR }}",
            "        run: terraform apply -no-color tfplan",
            "      - name: Record the deployment",
            "        run: |",
            "          echo \"### Deployed ${GITHUB_SHA::7} to " + env + "\" >> \"$GITHUB_STEP_SUMMARY\"",
            f"          echo \"Project {pid}, plan $(cut -c1-16 \"$TF_DIR/plan.sha256\"), run $GITHUB_RUN_ID.\" >> \"$GITHUB_STEP_SUMMARY\"",
            ""]


def _jobs_promote(pid, st, envs, plan_role, apply_role, d):
    """Promote one commit to the next environment: check it runs in the one before, plan (shown to the approvers), then
    in the protected environment plan again, compare and apply."""
    prev = {envs[i]: envs[i - 1] for i in range(1, len(envs))}
    roles = {e: _env_role(st, e, apply_role) for e in envs[1:]}
    if len(set(roles.values())) == 1:
        role_expr = next(iter(roles.values()))
    else:
        parts = " || ".join(f"inputs.environment == '{e}' && '{r}'" for e, r in roles.items())
        role_expr = "${{ " + parts + " }}"
    prev_expr = "${{ " + " || ".join(f"inputs.environment == '{e}' && '{p}'" for e, p in prev.items()) + " }}"
    env_block = ["    env:",                         # inputs reach scripts only through variables, never pasted into them
                 f"      TF_DIR: {d}/envs/${{{{ inputs.environment }}}}",
                 "      TARGET: ${{ inputs.environment }}",
                 "      PREVIOUS: " + prev_expr,
                 "      SHA: ${{ inputs.sha }}"]
    return ["  promote-plan:",
            "    name: Plan the promotion (read-only role)",
            "    if: github.event_name == 'workflow_dispatch'",
            "    runs-on: ubuntu-latest",
            "    permissions:",
            "      contents: read",
            "      id-token: write",
            "      deployments: read",
            *env_block,
            *_steps_setup(plan_role, "plan", ref="${{ inputs.sha }}"),
            "      - name: The commit must run in the environment before",
            "        env:",
            "          GH_TOKEN: ${{ github.token }}",
            "        run: python3 .orcastrator/ci.py deployed \"$PREVIOUS\" \"$SHA\"",
            *_plan_steps(pid, lock=False),
            "          rm -f tfplan",
            *_policy_step(),
            *_upload("orcastrator-promote-${{ inputs.environment }}"),
            "",
            "  promote:",
            "    name: Promote (plan again, compare, apply)",
            "    needs: promote-plan",
            "    runs-on: ubuntu-latest",
            "    environment: ${{ inputs.environment }}",
            "    permissions:",
            "      contents: read",
            "      id-token: write",
            *env_block,
            *_steps_setup(role_expr, "apply", ref="${{ inputs.sha }}"),
            f"      - uses: {ACTIONS['download']}",
            "        with:",
            "          name: orcastrator-promote-${{ inputs.environment }}",
            "          path: reviewed",
            *_plan_steps(pid, lock=True),
            *_policy_step(),
            "      - name: Stop if the plan differs from the one shown to the approvers",
            "        run: python3 .orcastrator/ci.py compare reviewed/plan.sha256 \"$TF_DIR/plan.json\"",
            "      - name: terraform apply",
            "        working-directory: ${{ env.TF_DIR }}",
            "        run: terraform apply -no-color tfplan",
            "      - name: Record the deployment",
            "        run: echo \"### Promoted ${SHA::7} from $PREVIOUS to $TARGET\" >> \"$GITHUB_STEP_SUMMARY\"",
            ""]


def _ver():
    from . import __version__
    return __version__


def project_meta(g, cfg, analysis=None):
    """.orcastrator.json in the project folder: what the workflow's helper reads (project id, resolved policy).
    Overrides made on a diagram node are given the Terraform addresses of that node, which is what a plan shows."""
    from . import policy
    pol = policy.resolved(g["settings"].get("policy"))
    by_node = {}
    for addr, node in ((analysis or {}).get("addr_map") or {}).items():
        by_node.setdefault(node, []).append(addr)
    for o in pol["overrides"]:
        if o["target"] != "*":
            o["addresses"] = sorted(by_node.get(o["target"], [])) or [o["target"]]
    return {"project": g["project"]["id"], "generated_by": f"Orcastrator {_ver()}", "policy": pol}


def files_for(g, analysis, cfg, envs=None):
    """{path in repo: text} for one proposal (None: delete the file). envs: {environment: its generated HCL}, written
    to <folder>/envs/<environment>/main.tf instead of <folder>/main.tf."""
    pid, d = g["project"]["id"], cfg["dir"]
    diagram = json.loads(json.dumps(g))
    diagram["settings"].pop("git", None)                   # local paths stay on this computer
    extra = {}
    if g["settings"].get("service"):                       # made with "New web service": the app side too
        from . import golden
        extra = golden.app_files(g["settings"]["service"], cfg.get("apply_role", ""), g["settings"].get("region", "us-east-1"))
    return {**extra,
        **({f"{d}/envs/{e}/main.tf": hcl for e, hcl in envs.items()} if envs else {f"{d}/main.tf": analysis["hcl"]}),
        f"{d}/{pid}.orca.json": json.dumps(diagram, indent=1) + "\n",
        f"{d}/.orcastrator.json": json.dumps(project_meta(g, cfg, analysis), indent=1) + "\n",
        f".github/workflows/{workflow_name(pid)}": workflow(g, cfg, list(envs) if envs else None),
        ".orcastrator/ci.py": CI_SOURCE.read_text(),
    }


# ---- AWS side: OIDC provider and the two roles (shown to the person, never run here) ------------------------------

def aws_roles_terraform(g, cfg, envs=None):
    repo, pid = cfg["repo"], g["project"]["id"]
    be = g["settings"].get("backend") or {}
    bucket, key = be.get("bucket", "YOUR-STATE-BUCKET"), be.get("key", f"orcastrator/{pid}/terraform.tfstate")
    if envs:                                                   # one state per environment
        key = f"orcastrator/{pid}/*/terraform.tfstate"
    env_names = envs or ["production"]
    subs = ", ".join(yq(f"repo:{repo}:environment:{e}") for e in env_names)
    # Promotions plan from the base branch ("Run workflow"), so with environments the plan role trusts that too.
    promo_note = ",\n# and for promotions started from the base branch" if envs else ""
    plan_subs = (f'["repo:{repo}:pull_request", "repo:{repo}:ref:refs/heads/{cfg["base"]}"]' if envs
                 else f'"repo:{repo}:pull_request"')
    return f'''# AWS side of the Orcastrator workflow for {repo}. Run it once, by hand, with an admin profile:
#   terraform init && terraform apply
# It creates GitHub's OIDC identity provider and two roles. No AWS keys are stored in GitHub.
terraform {{
  required_providers {{
    aws = {{
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }}
  }}
}}

provider "aws" {{
  region = "{g['settings'].get('region', 'us-east-1')}"
}}

# If your account already has this provider (one per account), import it instead:
#   terraform import aws_iam_openid_connect_provider.github arn:aws:iam::<account>:oidc-provider/token.actions.githubusercontent.com
resource "aws_iam_openid_connect_provider" "github" {{
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}}

# Plan role: read-only. Trusted only for pull requests of this repository (forks never get a token for it){promo_note}.
resource "aws_iam_role" "plan" {{
  name = "orcastrator-{pid}-plan"
  assume_role_policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Effect    = "Allow"
      Principal = {{ Federated = aws_iam_openid_connect_provider.github.arn }}
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {{
        StringEquals = {{
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = {plan_subs}
        }}
      }}
    }}]
  }})
}}

resource "aws_iam_role_policy_attachment" "plan_read" {{
  role       = aws_iam_role.plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}}

resource "aws_iam_role_policy" "plan_state" {{
  name = "terraform-state-read"
  role = aws_iam_role.plan.id
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [
      {{ Effect = "Allow", Action = "s3:ListBucket", Resource = "arn:aws:s3:::{bucket}" }},
      {{ Effect = "Allow", Action = "s3:GetObject", Resource = "arn:aws:s3:::{bucket}/{key}" }}
    ]
  }})
}}

# Apply role: trusted only for jobs that run in the protected GitHub environment(s) below, on the base branch.
resource "aws_iam_role" "apply" {{
  name = "orcastrator-{pid}-apply"
  assume_role_policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [{{
      Effect    = "Allow"
      Principal = {{ Federated = aws_iam_openid_connect_provider.github.arn }}
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {{
        StringEquals = {{ "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }}
        StringLike   = {{ "token.actions.githubusercontent.com:sub" = [{subs}] }}
      }}
    }}]
  }})
}}

# Narrow this to the services your project uses. PowerUserAccess cannot manage IAM; add the IAM actions your
# project needs (for example to create its instance roles) in a separate policy.
resource "aws_iam_role_policy_attachment" "apply_power" {{
  role       = aws_iam_role.apply.name
  policy_arn = "arn:aws:iam::aws:policy/PowerUserAccess"
}}

resource "aws_iam_role_policy" "apply_state" {{
  name = "terraform-state-write"
  role = aws_iam_role.apply.id
  policy = jsonencode({{
    Version = "2012-10-17"
    Statement = [
      {{ Effect = "Allow", Action = "s3:ListBucket", Resource = "arn:aws:s3:::{bucket}" }},
      {{
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = ["arn:aws:s3:::{bucket}/{key}", "arn:aws:s3:::{bucket}/{key}.tflock"]
      }}
    ]
  }})
}}

output "plan_role_arn" {{ value = aws_iam_role.plan.arn }}
output "apply_role_arn" {{ value = aws_iam_role.apply.arn }}
'''


# ---- propose a change ---------------------------------------------------------------------------------------------

def _git(args, cwd, net=False):
    r = core.git_net(args, str(cwd)) if net else core.run_git(args, str(cwd))
    if r["exit_code"] != 0:
        raise GitOpsError(f"git {args[0]} failed: {(r['stderr'] or r['stdout']).strip()[:400]}")
    return r["stdout"]


def _identity(cwd):
    """Use the clone's git identity; without one, the GitHub login's noreply address."""
    name = core.run_git(["config", "user.name"], str(cwd))["stdout"].strip()
    email = core.run_git(["config", "user.email"], str(cwd))["stdout"].strip()
    if name and email:
        return []
    st = core.GH_LOGIN.status()
    login = st.get("login") or "orcastrator"
    return ["-c", f"user.name={st.get('name') or login}", "-c", f"user.email={login}@users.noreply.github.com"]


def propose(g, analysis, cfg, work_root, title="", body="", envs=None, clock=time.time):
    """Branch, commit, push and open a pull request. Returns the proposal record."""
    pid = g["project"]["id"]
    if not core.GH_LOGIN.status().get("connected"):
        raise GitOpsError("Log in with GitHub first (on the Loom page). Orcastrator opens the pull request with that login.")
    clone = check_clone(cfg)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(clock()))
    branch = f"orcastrator/{pid}/{stamp}"
    work = Path(work_root) / f"{pid}-{stamp}"
    work.parent.mkdir(parents=True, exist_ok=True)
    _git(["fetch", "origin", cfg["base"]], clone, net=True)
    _git(["worktree", "add", "-b", branch, str(work), f"origin/{cfg['base']}"], clone)
    try:
        files = files_for(g, analysis, cfg, envs)
        if envs and (work / cfg["dir"] / "main.tf").exists():
            (work / cfg["dir"] / "main.tf").unlink()                 # now one folder per environment
            _git(["add", "-A", "--", f"{cfg['dir']}/main.tf"], work)
        for rel, text in files.items():
            p = work / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
            if rel.endswith("ci.py"):
                p.chmod(0o755)
        _git(["add", "--", *files], work)
        if not core.run_git(["diff", "--cached", "--quiet"], str(work))["exit_code"]:
            raise GitOpsError(f"Nothing to propose: {cfg['base']} already has exactly this version of the project.")
        msg = title or f"Orcastrator: update {g['project'].get('name', pid)}"
        _git([*_identity(work), "commit", "-m", msg, "-m", f"Proposed from Orcastrator (project {pid}, Terraform hash "
              f"{analysis['hash']})."], work)
        sha = _git(["rev-parse", "HEAD"], work).strip()
        _git(["push", "-u", "origin", branch], work, net=True)
        pr = core.gh(f"/repos/{cfg['repo']}/pulls", "", "POST",
                     {"title": msg, "head": branch, "base": cfg["base"], "body": pr_body(g, analysis, cfg, body), "draft": False})
    finally:
        core.run_git(["worktree", "remove", "--force", str(work)], str(clone))
        core.run_git(["branch", "-D", branch], str(clone))
        shutil.rmtree(work, ignore_errors=True)
    return {"number": pr.get("number"), "url": pr.get("html_url"), "branch": branch, "sha": sha, "hash": analysis["hash"],
            "title": msg, "time": int(clock())}


def pr_body(g, analysis, cfg, note=""):
    n = sum(1 for x in g["nodes"] if not str(x.get("type", "")).startswith("orca_"))
    warn = [i for i in analysis.get("issues", []) if i["sev"] == "warn"]
    lines = [note.strip(), ""] if note.strip() else []
    lines += [f"Proposed from **Orcastrator** for the project `{g['project']['id']}` ({n} resources, Terraform hash "
              f"`{analysis['hash']}`).", "",
              f"Files: `{cfg['dir']}/main.tf`, the diagram `{cfg['dir']}/{g['project']['id']}.orca.json` and the workflow "
              f"`.github/workflows/{workflow_name(g['project']['id'])}`.", "",
              "The workflow checks the format and validates the code, then posts the plan here (sensitive values removed). "
              "After merge it plans again and applies only if the plan is the same as the one reviewed here."]
    if warn:
        lines += ["", f"**{len(warn)} warning(s) in Orcastrator:**"] + [f"- {i['msg']}" for i in warn[:20]]
    return "\n".join(lines)


# ---- reading results back -----------------------------------------------------------------------------------------

PLAN_MARK = re.compile(r"<!-- orcastrator-plan (\{.*?\}) -->", re.S)


def plan_from_comments(comments, pid):
    for c in reversed(comments or []):
        m = PLAN_MARK.search(c.get("body") or "")
        if m:
            try:
                meta = json.loads(m.group(1))
            except ValueError:
                continue
            if meta.get("project") == pid:
                return dict(meta, url=c.get("html_url"), at=c.get("updated_at") or c.get("created_at"))
    return None


def checks_for(repo, sha):
    r = core.gh(f"/repos/{repo}/commits/{sha}/check-runs?per_page=50", "")
    out = [{"name": c.get("name"), "status": c.get("status"), "conclusion": c.get("conclusion"), "url": c.get("html_url")}
           for c in r.get("check_runs", [])]
    state = "pending" if any(c["status"] != "completed" for c in out) else \
        "failure" if any(c["conclusion"] in ("failure", "timed_out", "cancelled", "action_required") for c in out) else \
        "success" if out else "none"
    return {"state": state, "runs": out}


def status(g, cfg, proposals):
    """Pull requests of this project with their checks and plan, and the deployments of the base branch."""
    pid, repo = g["project"]["id"], cfg["repo"]
    out = {"pulls": [], "deployments": [], "connected": bool(core.GH_LOGIN.status().get("connected"))}
    if not out["connected"]:
        return out
    prs = core.gh(f"/repos/{repo}/pulls?state=all&per_page=30&sort=created&direction=desc", "")
    mine = [p for p in prs if str(p.get("head", {}).get("ref", "")).startswith(f"orcastrator/{pid}/")]
    for p in mine[:10]:
        item = {"number": p["number"], "title": p.get("title"), "url": p.get("html_url"), "state": p.get("state"),
                "merged": bool(p.get("merged_at")), "branch": p["head"]["ref"], "sha": p["head"]["sha"],
                "merge_sha": p.get("merge_commit_sha")}
        try:
            item["checks"] = checks_for(repo, item["sha"])
            item["plan"] = plan_from_comments(core.gh(f"/repos/{repo}/issues/{p['number']}/comments?per_page=50", ""), pid)
        except core.LoomError as e:
            item["error"] = str(e.detail)
        out["pulls"].append(item)
    runs = core.gh(f"/repos/{repo}/actions/workflows/{workflow_name(pid)}/runs?event=push&branch={cfg['base']}&per_page=20", "")
    for r in runs.get("workflow_runs", []):
        out["deployments"].append({"sha": r.get("head_sha"), "message": (r.get("head_commit") or {}).get("message", "").split("\n")[0],
                                   "status": r.get("status"), "conclusion": r.get("conclusion"), "url": r.get("html_url"),
                                   "at": r.get("created_at"), "run": r.get("id")})
    by_merge = {d["sha"]: d for d in out["deployments"]}
    for p in out["pulls"]:
        if p.get("merge_sha") in by_merge:
            p["deployment"] = by_merge[p["merge_sha"]]
    return out


def read_proposals(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return []


def add_proposal(path, rec):
    items = [rec] + read_proposals(path)
    Path(path).write_text(json.dumps(items[:50], indent=1))
