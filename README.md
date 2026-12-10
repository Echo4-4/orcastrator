# Orcastrator (AWS phase)

Draw your AWS infrastructure, get real Terraform. Edit the Terraform and the diagram follows.

    python3 orcastrator.py              # opens http://127.0.0.1:8420
    python3 orcastrator.py --port 9000 --no-browser

- Python 3.9+, standard library only. Terraform is optional (needed only for init/validate/plan/apply/destroy).
- Binds to loopback only; every API call needs a per-run token.
- Projects are stored in ~/.orcastrator/projects (change with --data-dir).
- Icons are the official AWS Architecture icon set, copied into static/icons.

Layout: orca/hcl.py (HCL parser), orca/providers/ (AWS schema, generate, parse, validate),
orca/reconcile.py (code -> diagram merge), orca/clone.py (duplicate a VPC with contents),
orca/runner.py (Terraform jobs), orca/server.py (HTTP API), static/index.html (UI).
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

## Page addresses

Every page has its own address, so refresh, Back/Forward, bookmarks and shared links work:

    /                         dashboard
    /aws                      AWS projects and templates
    /aws/<project>/<tab>      a project; tab is ov, arch, res or sec
    /servers                  EC2 servers
    /servers/<project>/<name> one server
    /orca                     Orca (Docker panel)
    /loom/<tab>               Loom; tab is diff, graph, tree, reflog or compare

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
orca/loom.py, static/loom.js.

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

## Loom (Git & GitHub) inside Orcastrator

The home page has a **Loom** card (and a sidebar entry). Unlike Orca, Loom is built in: there is no second server and
nothing to install. It uses Orcastrator's own address and per-run token, and follows the Light / Dark switch.

- Stage, commit, branch, fetch, pull, push, stash; diff, commit graph, file tree, reflog; read-only file viewer.
- Compare two folders and merge them; map any GitHub repo (tree, graph, files) without cloning; push over HTTPS with a
  token that is used for that one push only and never written to disk.
- A **Browse** button beside every path box opens a folder picker. `Ctrl/Cmd+K` opens the command palette.
- Backend: orca/loom.py (standard library only, routes under /api/loom/*). UI: static/loom.js, static/loom-ui.css
  (Loom's own styles, kept in a shadow root so they cannot clash with Orcastrator's) and static/loom.css (theme bridge).
- Tests: `python3 -m unittest discover -s tests -v`

