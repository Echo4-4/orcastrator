# Orcastrator (AWS phase)

Draw your AWS infrastructure, get real Terraform. Edit the Terraform and the diagram follows.

    python3 orcastrator.py              # opens http://127.0.0.1:8420
    python3 orcastrator.py --port 9000 --no-browser

- Version: see `python3 orcastrator.py --version` and [CHANGELOG.md](CHANGELOG.md).
- Python 3.9+, standard library only. Terraform is optional (needed only for init/validate/plan/apply/destroy).
- Binds to loopback only; every API call needs a per-run token.
- Projects are stored in ~/.orcastrator/projects (change with --data-dir).
- Icons are the official AWS Architecture icon set, copied into static/icons.

Layout: orca/hcl.py (HCL parser), orca/providers/ (AWS schema, generate, parse, validate),
orca/reconcile.py (code -> diagram merge), orca/clone.py (duplicate a VPC with contents),
orca/runner.py (Terraform jobs), orca/offline.py (offline export), orca/server.py (HTTP API), static/index.html (UI),
static/portable.js (project import and the offline export dialog).
Azure, GCP, Docker and Kubernetes plug in as new providers in orca/providers/.

## Servers: EC2 over SSH, Docker, Orca

An EC2 instance you apply in an AWS project becomes a **server** you can work on from Orcastrator (sidebar > Servers, or
the "Server ›" link on the instance's row in the project's Resources tab).

1. On the EC2 node, tick **Install Docker on first boot** (adds a startup script) and give it a **public IP**. For the login key,
   either tick **Create a new SSH key pair** (Orcastrator makes it on this computer with `ssh-keygen`; AWS and your Terraform files
   only ever get the public half, and the private `.pem` is kept in `~/.orcastrator/keys`) or type the name of a key pair you
   already have in AWS. Make sure the security group allows **port 22 from your address**, then Plan and Apply.
2. Open the server page. A key Orcastrator made is filled in for you (and has a **Download .pem** button). For your own key, press
   **Choose key file…** (or drop the `.pem` on the box); Orcastrator keeps a private copy in `~/.orcastrator/keys`
   (folder 700, file 600) that **Remove saved copy** deletes. You can still use a file by its path instead ("Use a file by its path
   instead"): then it is only handed to ssh and never copied. Press **Test connection**, then **Install Docker** if it isn't there yet (also works on instances created without the option).
3. Run Docker commands in the **Console** (each runs over ssh on the server), or press **Add to Orca** to manage the server's
   containers, images and volumes from the Orca page like any other host.

**Add to Orca** also adds the server's host key to `~/.ssh/known_hosts` (what answering "yes" to ssh's first-contact question does),
because Orca's ssh runs without a terminal and cannot ask. It skips this if the host is already known.

Notes: the console is one command at a time, not a full terminal (a copyable `ssh` line is shown for that). The address comes from the
project's terraform.tfstate, so it changes if the instance is stopped and started without an Elastic IP; Orca's saved host
must then be re-added. Needs the system `ssh` program. Code: orca/servers.py, static/servers.js, static/servers.css.

## Security group settings

On a project's **Security & IAM** tab (and the **Resources** tab), click any security group row to open its settings in a side
panel: group name, description, VPC, region, inbound and outbound rules (protocol, port, source or destination), the resources it
is attached to (EC2 rows link on to their Servers page), tags and any issues. Inbound rules open to 0.0.0.0/0 on ports other than
80 and 443 are marked "open to the internet". **Edit in diagram** jumps to the group in the Architecture tab. Esc or clicking
outside the panel closes it. Code: static/dash.js (`sgPanel`), static/dash.css.

## Servers shortcut inside Orca

The Orca page's top bar has a **Servers ›** button (with the number of servers) that opens the Servers page, so you can go
from the containers to the EC2 instance they run on without returning to the dashboard. Back returns to Orca.

### Choosing a key file

The picker uploads the file to Orcastrator on your own computer, because a browser never reveals a chosen file's real location.
It accepts unencrypted private keys only (a public key or a passphrase-protected key is refused with a message), up to 64 KB.
The copy is `~/.orcastrator/keys/uploaded-<project>-<server>.pem`; the key never goes into Terraform files or state.

## Import project

Export has three formats (main.tf, diagram .json, zip) and one more for offline use; **Import** is the matching button:

- **Import…** in a project's top bar, right beside **Export…**, and
- **Import project…** on the AWS projects page (you can also drop a file anywhere on that page).

Choose or drop one of:

| File | What you get |
| --- | --- |
| `<name>.orca.json` (Export > diagram .json) | the diagram exactly as exported: layout, settings, notes |
| `.zip` (Export > zip, or the offline zip) | the `.orca.json` inside it is used; a zip with only `.tf` files is imported as Terraform |
| `.tf` | Terraform code: Orcastrator draws what it recognises and keeps the rest as code blocks |

Import always makes a **new** project (name it in the dialog; a name already in use gets `-2`, `-3`...), so nothing you have is
overwritten. To pull Terraform into the project you already have open, use its **Code** tab (Replace diagram). A zip is read in
the browser and only the small diagram or `.tf` files are unpacked, so a very large offline zip is never uploaded. Limits: 6 MB
of text per import. Code: `import_project` in orca/server.py, static/portable.js.

## Export for use without internet

`terraform init` normally downloads the provider plugins (about 100 MB or more each). **Export > offline zip (no internet)...**
makes a zip that carries them, so `init` works on a computer with no connection:

1. In the dialog, tick the computer types the zip must work on (this computer is pre-ticked) and press **Download providers**.
   This needs Terraform (or OpenTofu) and the internet, once. It runs `terraform providers mirror -platform=...` into
   `<project>/tf/offline/providers` and `terraform providers lock -fs-mirror=...` so the lock file has checksums for every chosen platform.
2. Press **Download zip**. It holds `main.tf`, the `providers/` folder, `.terraform.lock.hcl`, the diagram (`<project>.orca.json`),
   `init-offline.sh` / `init-offline.bat` and `README-OFFLINE.txt`.
3. On the offline computer (Terraform installed, nothing else): run `./init-offline.sh` (Windows: `init-offline.bat`), which is
   `terraform init -plugin-dir=providers`. Then plan / apply as usual.

Notes: a plain `terraform init` without `-plugin-dir` still tries the internet (the README shows how to make it the default for a
terminal session). Only the plugin download is avoided; plan and apply still call your cloud provider's API. If you change the
diagram so it needs another provider, the dialog asks you to download again. Terraform modules are not included. Code:
orca/offline.py, the `offline` job in orca/runner.py, static/portable.js, tests/test_portable.py.

## Requirements

The **Requirements** page (sidebar, under Others, or `/requirements`) lists every program Orcastrator can use and whether
it is on this computer: Python 3.10+ and venv, Terraform or OpenTofu, ssh and ssh-keygen, git, Docker, access to the
Docker daemon, the Docker Compose v2 plugin, and the AWS CLI. Each entry says what it is needed for and shows install
commands for your system (Debian/Ubuntu/Kali, Fedora, Arch, macOS, Windows), with a Copy button and a system picker.
It only checks; it never installs anything. A badge on the sidebar link shows how many tools are missing.

Anywhere the app says a tool is missing, it links straight to that tool's entry: Terraform on the Run tab and in the
offline export, ssh on Servers, git on Loom, Docker on Loom's Docker projects, Orca's one-time setup, and inside Orca the
Stacks banner (Compose plugin) and the "Cannot reach the Docker host" error. The checks live in `orca/requirements.py`,
the page in `static/requirements.js` and `static/requirements.css`, and the data is served at `GET /api/requirements`.

## Help

The sidebar Help button opens `/help/<section>`, with steps and annotated screenshots. After UI changes run `python3 tools/help_shots/capture.py`, then `python3 tools/help_shots/build_text.py`.

## Page addresses

Every page has its own address, so refresh, Back/Forward, bookmarks and shared links work:

    /                         dashboard
    /aws                      AWS projects and templates
    /aws/<project>/<tab>      a project; tab is ov, arch, res, sec or dlv (Delivery)
    /servers                  EC2 servers
    /servers/<project>/<name> one server
    /orca                     Orca (Docker panel)
    /loom/<tab>               Loom; tab is diff, graph, tree, reflog, compare, sync, pr, branches, rebase,
                              conflicts, workspace, actions, issues, releases, history or stashes
    /requirements[/<tool>]    what this computer needs, with install commands (one tool highlighted)

The server answers each of these with the same single page (PAGE in orca/server.py) and static/router.js shows the
matching view. It stays on the standard library; no web framework is needed for this. Azure and GCP (coming soon)
send you back to the dashboard.

## Docker projects in Loom

When Loom opens it looks for Docker projects by itself and lists them under **Docker projects** (left column; ↻ scans again):

- folders of Compose stacks Docker already knows about, running or stopped, with how many containers are up (the stacks you start
  in Orca show up this way when they were started from a folder), and
- a bounded scan of your home folder (4 levels deep, about 4 seconds, skipping hidden folders, node_modules and virtualenvs)
  for `Dockerfile`, `*.dockerfile` and `docker-compose.yml` / `compose.yml` files.

Files nested in a git repo are grouped under that repo. Click a project to open it in Loom. A folder that isn't a git repo yet has a
**track** button, which runs `git init` there and opens it; nothing is changed until you press it. Code: `docker_projects` in
orca/loom.py, static/loom/orca.js.

## Orca (Docker panel) inside Orcastrator

The home page has an **Orca** card. Opening it starts the Orca Docker control panel and shows it inside
Orcastrator; everything else in Orcastrator runs as before.

- First time only: press "Set up Orca". It creates a private virtualenv at ~/.orcastrator/orca-venv and
  installs the panel's packages there (needs Python 3.10+ and the python3-venv package on Debian/Ubuntu).
  Orcastrator itself stays standard-library only.
- After that, opening the Orca page starts the panel on a free local port (from 8421 up), with its own
  random access token, bound to 127.0.0.1.
- "Stop Orca" shuts it down. It also stops when Orcastrator exits. Leaving the page keeps it running.
- The panel code lives in orca_panel/ (its own README: how it works, tests). Orcastrator launches it via
  orca/panel.py. Panel data is kept in ~/.orcastrator/orca.
- Orca reaches a remote server (the **Add to Orca** button on the Servers page) over `ssh://`, which needs the `paramiko` package
  even though the system `ssh` does the connecting. If you set Orca up before this was added, the Orca page asks for the
  one-time setup again: press **Set up Orca** (it only adds what is missing), then open Orca again. Stop Orca first if it is running.
  By hand: `~/.orcastrator/orca-venv/bin/pip install paramiko` (`Scripts\\pip` on Windows), then Stop and reopen Orca.
- Orca talks to Docker through the local socket, so your user needs permission to use Docker.

### Port links

Anywhere Orca shows a container with a published port (the Containers list, a container's Deep Dive page and the
Run dialog once the container is up), it shows the full link, e.g. `http://localhost:8080`, with a copy button.
Random host ports are resolved after start. For remote Docker hosts the link uses that host's address.
Ports that are not published to the host (no `-p`) have no link, because nothing is reachable there.

## New web service (golden path)

On the AWS projects page, **New web service** asks four things: a name, a GitHub repository (optional), a size
(small, medium, large) and whether it needs a Postgres database. Then it shows everything it will make, before
anything is saved:

- **Every resource**, with why it is there: a VPC over two zones, a load balancer, the server(s) running Docker, a
  target group that checks `/healthz`, an ECR registry (scan on push, immutable tags, last 30 images kept), a
  CloudWatch log group (30 days), an SNS topic and alarms (server errors, unhealthy servers, CPU, and database CPU
  and storage), and optionally the database.
- **Every file**: `main.tf`, and the app side under `apps/<name>/` (a Dockerfile with a health check and a non-root
  user, a small starter app that answers `/healthz`, a README) plus `.github/workflows/<name>-app.yml`, which builds
  the image, pushes it to ECR, waits for the scan, deploys it to the servers with SSM (no SSH) and checks the health
  endpoint. It uses GitHub OIDC with the project's apply role and the protected `production` environment.
- **The main cost items** per month, from AWS list prices for us-east-1 (an estimate, before free tier, taxes and data
  transfer).

Safe defaults: only the load balancer can reach the servers, no SSH (Session Manager), IMDSv2, encrypted disks, the
database private and encrypted with its password managed by AWS (never in the code), 7-day backups, deletion
protection and a final snapshot. Two choices are explained on the preview: the servers sit in public subnets without
a NAT gateway (saves about $33 a month; they still accept traffic only from the load balancer), and the listener is
plain HTTP until you add a certificate (the policy warns).

**Create the project** saves exactly what was previewed (the server checks the preview's hash) and links the
repository. Nothing is created in AWS: review it, then Plan and Apply, or Propose change, which commits the app files
with the infrastructure.

Code: orca/golden.py, static/golden.js.

## Delivery tab

Each AWS project has a **Delivery** tab (`/aws/<project>/dlv`): where its Terraform state is kept, and (in later
versions) how its changes reach AWS.

### Shared state in S3

By default a project's state stays on this computer (`tf/terraform.tfstate` in the project folder). That is right for
one person. For a team, or for the Git workflow, switch the project to **Shared in S3**:

- Orcastrator writes a `backend "s3"` block with `encrypt = true` and **S3 native locking** (`use_lockfile = true`: a
  `.tflock` file next to the state; no DynamoDB table). The block holds only the bucket, key, region and an optional
  KMS key id. No credentials: AWS access comes from your profile, environment or SSO as usual.
- S3 locking needs **Terraform 1.10+ or OpenTofu 1.10+**. The tab shows the version found, and every run checks it
  and stops with a clear message if it is older.
- **Orcastrator never creates the bucket.** The tab gives you a small Terraform file (`state-bucket.tf`, also a
  download) and the same steps as AWS CLI commands: versioning on, KMS encryption, all public access blocked, ACLs
  off, plain-HTTP requests refused, old versions kept for 90 days, `prevent_destroy`. It also shows a least-privilege
  IAM policy for this project's state object and its lock file.
- The settings are checked on the server (bucket name, key path, region, KMS key format), not only in the page.

**Moving existing local state to S3**

1. Create the bucket once with `state-bucket.tf` or the CLI commands (it costs a few cents a month).
2. On the Delivery tab choose **Shared in S3**, enter the bucket, press **Save**.
3. Press **Migrate state**. Orcastrator first copies `terraform.tfstate` (and its `.backup`) to
   `tf/state-backups/<time>/` and checks the copy's SHA-256, then runs `init -migrate-state`, then checks that every
   resource is in the new state. Only then does it remove the local files (the checked copies stay). If anything is
   missing it stops and removes nothing.
4. Run **Plan**: it should report no changes.

Until you migrate, Plan, Apply and Destroy refuse to run against the new backend, because an empty bucket would make
Terraform plan to create everything again. **Back up now** makes a copy at any time. To go back to local state,
choose **On this computer**, save, and migrate again.

Doing it by hand instead:

    cd ~/.orcastrator/projects/<project>/tf
    mkdir -p state-backups/manual && cp terraform.tfstate* state-backups/manual/
    terraform init -migrate-state
    terraform plan        # expect: No changes

Code: orca/remote_state.py, the `migrate` action in orca/runner.py, static/delivery.js.

### Changes through Git

Link a project to a GitHub repository on the Delivery tab: the repository (`owner/name`), a local clone of it, the
base branch and a folder for the project (default `infra/<project>`).

**Propose change** (needs the GitHub login from the Loom page) works in a separate git worktree, so your own checkout
and its uncommitted work are never touched. It creates the branch `orcastrator/<project>/<time>` from the base
branch, writes `main.tf`, the diagram (`<project>.orca.json`, without local paths), `.orcastrator.json` (the policy
the workflow reads), the workflow and `.orcastrator/ci.py`, commits, pushes and opens a pull request.

The generated workflow, `.github/workflows/orcastrator-<project>.yml`:

| Job | When | AWS access |
|---|---|---|
| Format and validate | every pull request and push | none |
| Plan | pull requests from this repository only; **never from forks** | read-only plan role (OIDC) |
| Apply | push to the base branch (after merge), in the GitHub environment `production` | separate apply role (OIDC) |

- **No AWS keys are stored.** Both jobs get short-lived credentials through GitHub OIDC. The Delivery tab gives you the
  Terraform for the OIDC provider and the two roles: the plan role trusts only `repo:<owner/name>:pull_request` and
  has `ReadOnlyAccess` plus read access to the state; the apply role trusts only the `production` environment.
  Run it once by hand, paste the two role ARNs into the form, and protect the `production` environment in GitHub
  (required reviewers, base branch only).
- **Sensitive values are removed from the plan.** `ci.py redact` keeps only addresses, actions and non-sensitive
  values (everything Terraform marks sensitive, plus values that look like keys, passwords or user data). The raw
  plan never leaves the runner; only the redacted plan, its fingerprint and a summary are uploaded and posted on the
  pull request.
- **The reviewed plan is the applied plan.** After merge, the apply job plans again, downloads the fingerprint of
  the plan that was reviewed in the pull request, and stops without applying if they differ (for example because
  of another merge or a change made outside Terraform).
- Plan and apply need shared state (S3, above) and the two roles. Without them the workflow only checks and
  validates, and says why in a comment at its top.

Back in Orcastrator, the card lists the project's pull requests with their checks, the plan posted on each, and the
deployment run of each merged commit on the base branch.

Code: orca/gitops.py, orca/ci/ci.py (copied into the repo as `.orcastrator/ci.py`), static/delivery.js.

### Policy

The **Policy** card on the Delivery tab sets every warning Orcastrator gives to **off**, **warn** or **block**, per
project. By default these are blocked: SSH, RDP or all traffic open to the internet; publicly accessible databases;
unencrypted database storage; unencrypted EBS volumes. Everything else warns.

- **Enforced on the server.** A blocked finding is a blocking issue: Plan, Apply and Propose change refuse to run.
  The policy is changed only through its own routes, so saving a diagram cannot change it.
- **Also on the plan.** After every Plan, the same rules run on Terraform's plan itself, which also covers
  resources written as raw HCL that the diagram cannot check. Apply refuses a plan with blocked findings.
- **And in the workflow.** Propose change writes the policy to `<folder>/.orcastrator.json`. The plan job and the
  apply job run `ci.py policy` on the plan and fail on any blocked finding, so a change made outside Orcastrator is
  held to the same rules.
- **Overrides need a reason.** "Allow…" on a blocked finding records an override with a written reason (10+
  characters), who made it and when. Lowering a rule's level needs a reason too. Overrides can be revoked. Every
  change is appended to `<project>/policy-log.jsonl`, which the app never rewrites, and shown under History.
- **Checkov and Trivy** are optional and off until turned on. Set to warn or block, they run here when installed
  (Run scanners) and in the workflow's check job, which installs them (Checkov with pip, Trivy as its pinned
  container image). Warn never fails the job; block does.

Code: orca/policy.py, the `policy` command in orca/ci/ci.py, static/delivery.js.

### Environments

Turn on **Environments** on the Delivery tab to run a project as **dev**, **staging** and **production**.

- **Separate state and settings.** Each environment has its own working folder and state (`envs/<env>/tf` in the
  project folder, or `orcastrator/<project>/<env>/terraform.tfstate` in the S3 bucket), and its own region, AWS
  profile or role to assume, and optional overrides (instance type, database class, multi-AZ). Resources get an
  `Environment` tag. Use a separate AWS account per environment where you can: names such as the load balancer's
  are the same in each.
- **The same version moves on.** **Release diagram** saves a snapshot of the diagram as a version and puts it in dev.
  **Promote** moves the version that *runs* in one environment to the next (dev to staging, staging to production),
  one step at a time; it is refused until that version's Apply has succeeded there. Editing the diagram never
  changes what staging or production run: release it to dev and promote it again.
- **Production needs approval.** Each version promoted to production needs a written reason before Apply (or
  Destroy) can run. This is checked on the server, and saving a diagram cannot forge or remove it. Destroy asks
  you to type `<project>/<env>`.
- Every release, promotion, approval and run is appended to `env-log.jsonl` (History on the card).

**With Git.** When environments are on, Propose change writes `<folder>/envs/<env>/main.tf` for each environment
(all from the same diagram), and the workflow:

- plans dev on pull requests and applies dev after merge (comparing with the reviewed plan, as before);
- promotes a commit with **Actions → this workflow → Run workflow**: choose staging or production and give the
  full commit SHA. `promote-plan` checks that the commit deployed successfully in the environment before (GitHub's
  deployment records), plans with the read-only role and shows the plan; `promote` runs in the GitHub environment
  (so production waits for its reviewers), plans again, stops if the plan differs from the one shown, and applies.
- An environment can use its own apply role (another AWS account); the AWS roles Terraform trusts
  `environment:dev`, `environment:staging` and `environment:production`, and lets the plan role run from the base
  branch for promotions.

Code: orca/envs.py, the environment routes in orca/server.py, `_jobs_promote` in orca/gitops.py, static/delivery.js.

## Loom (Git & GitHub) inside Orcastrator

The home page has a **Loom** card (and a sidebar entry). Unlike Orca, Loom is built in: there is no second server and
nothing to install. It uses Orcastrator's own address and per-run token, and follows Orcastrator's Light / Dark switch
(Loom's own themes are not offered here). This is the full, current Loom:

- Stage, commit, branch, fetch, pull, push, stash, amend, revert, cherry-pick; stage or discard single **hunks and lines**.
- **Sync** (pull, then push, with a clear explanation when it can't), the **error doctor** (plain-language fixes for git
  errors) and a **conflict resolver** (ours / theirs / both per conflict, then continue).
- **Interactive rebase** (reorder, squash, reword, drop), **branch health and review** (stale, merged, ahead / behind),
  and a **workspace** of several repos with their state at a glance. **Settings** (density, text size, animations, git).
- **Login with GitHub**, then **pull requests and reviews**, **Actions** runs with logs, re-run, cancel and dispatch,
  status **badges**, workflow **templates** and **deployment approvals**, **issues**, **tags and releases**.
- A **secret scan** on every commit (it stops a commit that adds a key or password, with a masked preview),
  **blame**, **file history**, **clone**, the **stash list**, and the commit graph, tree, reflog and folder compare.
- Every tab has its own address (`/loom/actions`, `/loom/pr`...). Press `?` inside Loom for its own help.

### Login with GitHub

Loom's **Login with GitHub** uses GitHub's device flow: you copy a short code, approve it on github.com, and Orcastrator
receives a token that only works for the repositories you choose. There is no client secret anywhere in Orcastrator.

- Orcastrator signs in through Loom's GitHub App, so **GitHub's pages show the name "Loom by Echo404"**. The page says so
  under the login button.
- The login is Orcastrator's own: it is kept in the system keychain (macOS Keychain, Windows Credential Manager, Secret
  Service / KWallet on Linux) under the name `orcastrator-github`, separate from the standalone Loom's (`loom`). The
  keychain needs the optional `keyring` package (`pip install keyring`). Without it, the login is kept in memory only and
  you log in again after a restart.
- Tokens are never written to Loom's settings file, logs or API responses, and the page never sees them.
- To use your own GitHub App (device flow enabled), set its client ID and slug before starting Orcastrator:

      export ORCA_GITHUB_CLIENT_ID=Iv23li...      # default Iv23liKZ8eyQVXIi3l0g (Loom by Echo404)
      export ORCA_GITHUB_APP_SLUG=your-app-slug   # default loom-by-echo404
      python3 orcastrator.py

Loom's settings are saved in Orcastrator's data folder (`loom-settings.json`, next to your projects).

### How Loom is built in, and how to update it

Loom's Git and GitHub logic lives in one standard-library file, `loom_core.py`, in the Loom project. Orcastrator keeps an
unchanged copy of it and of Loom's page:

| File | What it is |
| --- | --- |
| `orca/loom_core.py` | Loom's core, copied as is. Never edit it here. |
| `orca/loom_core.json` | Which Loom it came from: core version, Loom commit and branch, SHA-256 of both copies. |
| `orca/loom.py` | Thin layer: Orcastrator's GitHub App, keychain name and settings file, the Docker project finder, and the table of `/api/loom/*` routes. |
| `static/loom/index.html` | Loom's page, copied as is plus three tags that load the files below. |
| `static/loom/orca-pre.js` | Sends the page's API calls to `/api/loom/*` with Orcastrator's token. |
| `static/loom/orca.js`, `orca.css` | Orcastrator's theme, address bar, status pill, Docker projects, login note and help. |
| `static/loom.js`, `static/loom.css` | The Loom view in Orcastrator: hosts the page in a frame (which keeps the two pages' styles apart) and hands it the token, which never appears in an address. |

To take a newer Loom:

    python3 tools/update_loom_core.py ../loom --check   # is the copy current? (exit code 1 if not)
    python3 tools/update_loom_core.py ../loom           # copy loom_core.py and index.html, update loom_core.json
    python3 -m unittest discover -s tests -v

A test checks that both copies still match their SHA-256 in `loom_core.json`, so a hand edit is caught. If Loom adds a
route, add it to `ROUTES` in `orca/loom.py`.

## Tests and continuous integration

    python3 -m unittest discover -s tests -v              # Orcastrator: standard library only
    cd orca_panel && pip install -r requirements.txt pytest httpx && python3 -m pytest -q tests   # the Orca panel

GitHub Actions (`.github/workflows/tests.yml`) runs both on every push and pull request. The Orcastrator job installs no
packages, so a change that quietly needs one fails there.

