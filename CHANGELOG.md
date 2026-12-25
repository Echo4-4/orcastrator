# Changelog

All notable changes to Orcastrator. The version lives in `orca/__init__.py` (`python3 orcastrator.py --version`
prints it, and the sidebar shows it under the Orcastrator name). Versions follow [Semantic Versioning](https://semver.org): a new feature raises
the middle number, a fix raises the last one.

## 0.7.0: Environments

- Dev, staging and production per project, each with its own state (folder or S3 key) and settings (region,
  profile or role, instance type, database class, multi-AZ).
- Versions: release the diagram to dev, then promote the same version one step at a time, only once it runs in the
  environment before. Production needs a written approval per version, checked on the server.
- GitHub workflow: dev after merge; "Run workflow" promotes a commit to staging or production after checking it
  deployed in the environment before, with the plan shown before the environment's approval and compared before
  apply. Per-environment apply roles.
- Environments card on the Delivery tab, with history.

## 0.6.0: New web service

- **New web service** on the AWS projects page: name, repo, size, database. Shows every resource, every file and the
  main monthly costs before anything is saved, then creates the project exactly as previewed.
- Infrastructure with safe defaults (load balancer, Docker servers without SSH, health check, ECR, logs, alarms,
  optional private encrypted Postgres with an AWS-managed password), plus a Dockerfile, a starter app and a
  build-and-deploy workflow (OIDC, SSM, health check). Propose change commits the app files too.
- Fix: settings Orcastrator has no field for (read from imported Terraform) were dropped from the generated code;
  they are now written back verbatim.
- Fix: `=` alignment around heredocs (such as the Install Docker user data) now matches `terraform fmt`, so the
  workflow's format check passes. The state bucket and OIDC role files are fmt-clean too.

## 0.5.0: Policies

- Every warning can be off, warn or block per project. Blocked by default: SSH/RDP open to the internet, public
  databases, unencrypted database storage and EBS volumes.
- Enforced on the server (Plan, Apply and Propose change refuse; saving a diagram cannot change the policy), on the
  plan itself (covers raw HCL; Apply refuses a blocked plan) and in the GitHub workflow (plan and apply jobs).
- Overrides and lowered levels need a written reason; all changes are appended to an append-only history.
- Optional Checkov and Trivy, here when installed and in the workflow's check job.

## 0.4.0: Changes through Git

- Link a project to a GitHub repository. **Propose change** commits the Terraform, the diagram and the workflow on a
  new branch (in a separate worktree) and opens a pull request through Loom's GitHub login.
- Generated GitHub Actions workflow: format and validate without AWS access; plan with a read-only role for pull
  requests from the repo (never forks); apply after merge with a separate role in the `production` environment.
  AWS access is GitHub OIDC only. The Delivery tab gives the Terraform for the OIDC provider and both roles.
- Plans are redacted (no sensitive values), fingerprinted and posted on the pull request. Before applying, the
  workflow plans again and stops if the plan differs from the reviewed one.
- The Delivery tab shows the project's pull requests, their checks and plans, and links each commit to its deployment.

## 0.3.0: Shared state in S3

- New **Delivery** tab on every AWS project (`/aws/<project>/dlv`).
- Optional S3 remote state per project: encrypted, S3 native locking (`use_lockfile`), checked on the server.
  Terraform or OpenTofu 1.10+ is required for it, and every run checks the version.
- Steps to create the state bucket (Terraform file or AWS CLI): versioning, KMS encryption, public access blocked,
  TLS only. Orcastrator never creates it. A least-privilege IAM policy for the state is shown too.
- **Migrate state**: backs up local state (with checksums) to `tf/state-backups/`, runs `init -migrate-state`, checks
  every resource arrived, and only then removes the local files. **Back up now** at any time.
- Runs refuse to use a new backend while the state still sits in the old one.
- An S3 backend written in the code editor is read back into the project's settings.

## 0.2.0: The latest Loom

- Loom inside Orcastrator is now the full, current Loom: sync, error doctor, conflict resolver, hunk and line staging,
  interactive rebase, branch health and review, workspace, settings, Login with GitHub, pull requests and reviews,
  Actions runs, logs, badges, templates and deployment approvals, issues, tags and releases, secret scan on commit,
  blame, file history, clone, amend, revert, cherry-pick and the stash list.
- Loom's Git and GitHub logic now comes from Loom's standard-library `loom_core.py`, copied unchanged into
  `orca/loom_core.py`. `orca/loom_core.json` records the Loom version and commit; `tools/update_loom_core.py` updates
  the copy (and Loom's page) and `--check` says whether it is current. `orca/loom.py` is now a thin layer over it.
- Login with GitHub (device flow, no client secret) through Loom's GitHub App, so GitHub shows "Loom by Echo404"; the
  page says so under the button. The login is kept in the system keychain as `orcastrator-github`, separate from the
  standalone Loom's, or in memory only without `keyring`. `ORCA_GITHUB_CLIENT_ID` and `ORCA_GITHUB_APP_SLUG` select
  another GitHub App.
- Loom follows Orcastrator's Light / Dark switch and keeps the Docker project finder and page addresses; every Loom tab
  now has an address (`/loom/actions`, `/loom/pr`...). Loom's settings are saved in Orcastrator's data folder.
- Changed: reading a file that does not exist through `/api/loom/file` now answers 404 (was 400), as Loom does.
- Help screenshots for Loom updated.
- Fixed: the version number now shows in the sidebar (0.1.1 put it on the old home page, which the dashboard replaces).

## 0.1.1: Housekeeping

- `.gitignore`, so Python caches, virtualenvs, Terraform state, `.terraform/`, `.pem` keys and `.env` files are never committed.
  The `__pycache__` folders that were committed before are no longer tracked.
- GitHub Actions workflow (`.github/workflows/tests.yml`) that runs both test suites on every push and pull request:
  `tests/` on Python 3.10 and 3.13 with no packages installed (so it also proves Orcastrator needs only the standard library),
  and `orca_panel/tests/` with the panel's packages.
- Version number: `--version` flag, shown on the home page and in the startup banner. This changelog.

## 0.1.0: First AWS release

Everything before the changelog existed, from the project's history:

- Draw AWS infrastructure and get real Terraform; edit the Terraform and the diagram follows. Templates, auto-layout,
  duplicate a VPC with its contents, snapshots and restore.
- Run Terraform (init, validate, plan, apply, destroy) with run history.
- Export as `main.tf`, diagram `.json`, zip, or an offline zip that carries the provider plugins. Import any of them.
- Servers: SSH into EC2 instances, install Docker, a command console, upload or generate `.pem` keys.
- Security group settings panel.
- Orca, the Docker control panel, built in (optional virtualenv), with a Servers shortcut and port links.
- Loom (Git & GitHub) built in, with a Docker project finder.
- Requirements page with install commands for each system, and a Help section with screenshots.
- Page addresses for every view.
