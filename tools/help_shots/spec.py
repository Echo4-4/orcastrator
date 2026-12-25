"""Help content: every screenshot with its numbered marks and the text shown beside it.
capture.py reads MARKS (selector per number) to draw the red circles; build.py writes static/help-data.js from this file."""

def m(sel, text, anchor='tl', box=True, off=(0, 0)):
    return dict(sel=sel, text=text, anchor=anchor, box=box, off=list(off))

SB = lambda n: f'.sb [data-n="{n}"]'
SHOTS = {}

SHOTS['home'] = dict(alt='The Orcastrator home page', marks=[
    m(SB('Home'), 'Home: this overview page. Every page has a Home button that brings you back here.', 'r', off=(-6, 0)),
    m(SB('AWS'), 'AWS: your AWS projects (draw infrastructure, get Terraform).', 'r', off=(-6, 0)),
    m(SB('Servers'), 'Servers: the EC2 instances from your AWS projects, which you can reach over SSH.', 'r', off=(-6, 0)),
    m([SB('Azure'), SB('GCP')], 'Azure and GCP: greyed out with a "Soon" tag. They are not available yet.', 'r', off=(-6, 0)),
    m(SB('Orca'), 'Orca: the Docker control panel (containers, images, volumes, networks, stacks).', 'r', off=(-6, 0)),
    m(SB('Loom'), 'Loom: the built-in Git and GitHub screen.', 'r', off=(-6, 0)),
    m(SB('Requirements'), 'Requirements: checks which programs this computer has. The small number is how many are missing.', 'r', off=(-6, 0)),
    m(SB('Help'), 'Help: this documentation.', 'r', off=(-6, 0)),
    m('.srch', 'Search box (Ctrl or Cmd + K): jump to a project, Orca, Loom or Requirements by typing its name.', 'bl'),
    m('#home .tsw', 'Light / Dark switch. The choice is remembered and every page follows it.', 'br'),
    m('.strip', 'Status strip: whether Terraform is installed and its version, plus your project, resource and issue counts.', 'tl'),
    m('.cards', 'Tool cards. Click Open on a card to enter that tool.', 'tl', box=False, off=(8, 8)),
    m('table.t', 'Your projects with their status. Open continues a project; Delete removes the local files (real AWS resources are not touched).', 'tl'),
])

SHOTS['soon'] = dict(alt='Azure and Google Cloud shown as coming soon', marks=[
    m(['.sb [data-n="Azure"]', '.sb [data-n="GCP"]'], 'The Azure and GCP sidebar entries are locked and tagged "Soon". Clicking them does nothing yet.', 'r', off=(-6, 0)),
    m('.cd.lk >> nth=0', 'The Azure card (Cloud provider, "Coming Soon"). Hovering shows "Azure integration coming in v2.0."', 'tr'),
    m('.cd.lk >> nth=1', 'The Google Cloud card (Cloud provider, "Coming Soon"). Hovering shows "GCP integration coming in v2.0."', 'tr'),
])

SHOTS['aws-projects'] = dict(alt='The AWS projects page', marks=[
    m('.ib2', 'Back to the home page.'),
    m('input[placeholder^="Project name"]', 'Name for the new project. Type several names separated by commas to create several projects at once.'),
    m('.tpls .tp >> nth=0', 'Blank canvas: start with nothing and drag resources in yourself.'),
    m('.tpls .tp >> nth=1', 'Public web server: a VPC, public subnet, internet gateway, security group and one EC2 instance, ready to adjust.'),
    m('.tpls .tp >> nth=2', '3-tier VPC: two availability zones with a load balancer, app instances, Postgres, S3 and an IAM role.'),
    m('#hubimp', 'Import project: bring in a diagram file (.orca.json), a zip export or Terraform (.tf). You can also drop a file on this page.'),
    m('.pgrid2 .cd >> nth=0', 'A saved project with its resource count and a status badge (Clean, warnings or errors).'),
    m('.pgrid2 .cd >> nth=0 >> .go', 'Open: continue working on that project.', 'bl'),
])

SHOTS['aws-canvas'] = dict(alt='The Architecture tab of an AWS project', marks=[
    m('#orcabtn', 'Orca: opens the Docker control panel. Your project is saved first.', off=(4, 12)),
    m(['#proj', '#newp'], 'Switch to another project, or press New to go to the project chooser.', off=(4, 12)),
    m('#pname', 'The project name. Edit it to rename the project. "saved" means your last change is stored.', off=(4, 12)),
    m('#region', 'AWS region used when the Terraform is generated.', 'bl'),
    m('#auth', 'AWS check: confirms your credentials work before you apply.', 'bl'),
    m(['#layout', '#snap', '#vers'], 'Tidy re-arranges the diagram neatly. Snapshot saves a restore point (it asks for an optional label). History lists your snapshots, each with a Restore button.', 'bl'),
    m(['#impp', '#exp'], 'Import brings a project in. Export gives you main.tf, a diagram .json, a zip, or the offline zip.', 'br'),
    m(['#subnav button >> nth=0', '#subnav button >> nth=3'], 'Project tabs: Overview, Architecture (this page), Resources and Security & IAM.', 'bl', off=(14, 4)),
    m('#palette', 'Resource palette. Click an item (VPC, Subnet, EC2 instance, S3 bucket, RDS...) to add it to the canvas.', 'tr'),
    m('#nodes .card >> nth=3', 'A resource on the canvas. Drag it to move it; click it to edit it on the right.', 'br'),
    m('#zin, #zout, #zfit', 'Zoom in, zoom out, and Fit (show the whole diagram).', 'tl'),
    m('#side', 'Side panel with four tabs: Inspect, Code, Issues and Run.', 'tl'),
])

SHOTS['aws-inspector'] = dict(alt='Editing an EC2 instance in the Inspect tab', marks=[
    m('#nodes .card.sel', 'The selected resource is outlined in orange.', 'tl'),
    m('#side >> text=EC2 instance >> nth=0', 'What you selected: the resource type and its Terraform address.', 'tl'),
    m('#side input >> nth=0', 'Name (the Terraform identifier). It must be unique and use letters, numbers and underscores.', 'tl'),
    m('#side select >> nth=1', 'Instance type, for example t3.micro.', 'tl'),
    m('#side label:has-text("Create a new SSH key pair")', 'Create a new SSH key pair: Orcastrator makes the key on this computer; AWS and your Terraform only ever receive the public half.', 'tl'),
    m('#side label:has-text("Public IP")', 'Public IP: needed to reach the server from the Servers page.', 'tl'),
    m('#side label:has-text("Install Docker on first boot")', 'Install Docker on first boot: adds a startup script so Docker is ready on the new instance.', 'tl'),
    m('#side button:has-text("Add tag")', 'Tags added to the resource in AWS.', 'tl'),
    m('#side button:has-text("Duplicate")', 'Duplicate copies this resource; Delete (next to it) removes it from the diagram.', 'tl'),
])

SHOTS['aws-code'] = dict(alt='The Code tab showing generated Terraform', marks=[
    m('#side textarea', 'The Terraform generated from your diagram. You can edit it by hand.', 'tl'),
    m('#side button:has-text("Apply code to diagram")', 'Apply code to diagram: redraws the diagram from your edited code. Resources Orcastrator does not model are kept as raw code blocks.', 'tl'),
    m('#side button:has-text("Reset")', 'Reset: throw away your edits and show the generated code again.', 'tl'),
    m('#side button:has-text("Replace diagram")', 'Replace diagram: use the code in the box as the whole project (for example pasted Terraform).', 'tl'),
])

SHOTS['aws-issues'] = dict(alt='The Issues tab listing a warning', marks=[
    m('#side button:has-text("Issues") >> nth=0', 'Issues tab. It lists problems found while you draw, before you run Terraform.', 'tl'),
    m('#side .issue >> nth=0', 'One finding. Click it to select the resource that caused it and fix it in Inspect. ● is an error, ○ is a warning.', 'tl'),
])

SHOTS['aws-run'] = dict(alt='The Run tab with Terraform buttons', marks=[
    m('#side >> text=/Terraform v|OpenTofu|not installed/', 'Shows whether Terraform (or OpenTofu) was found. If not, a link opens the Requirements page.', 'tl'),
    m('#side button:text-is("init")', 'init: downloads the provider plugins (needs internet, unless you used the offline export).', 'b'),
    m('#side button:text-is("validate")', 'validate: checks the code for mistakes.', 'b'),
    m('#side button:text-is("plan")', 'plan: shows what would change in AWS. Nothing is created.', 'b'),
    m('#side button:text-is("apply")', 'apply: creates or changes the real AWS resources.', 'b'),
    m('#side button:text-is("destroy")', 'destroy: removes the resources this project created.', 'b'),
    m('#side >> text=Run history', 'Run history: earlier init, plan, apply and destroy runs with their output.', 'bl', off=(0, 6)),
])

SHOTS['aws-overview'] = dict(alt='The Overview tab of a project', marks=[
    m('#awsview .ac >> nth=0', 'Infrastructure health: the share of resources that pass validation and how many of each service you have.', 'tl'),
    m('#awsview .ac >> nth=1', 'Counts of EC2 instances, S3 buckets, resources and critical issues.', 'tl'),
    m('#awsview .ac.fd >> nth=0', 'Findings: the same problems the Issues tab lists. Click one to open that resource.', 'tl'),
    m('#awsview .ac.w4', 'Resource inventory: a table of the resources in this project.', 'tl'),
])

SHOTS['aws-resources'] = dict(alt='The Resources tab', marks=[
    m('#awsview table.t', 'Every resource with its service, region, validation status and main setting (size, CIDR, engine...).', 'tl'),
    m('#awsview [data-srv] >> nth=0', 'Server ›: opens that EC2 instance on the Servers page.', 'tr'),
    m('#awsview tr[data-sg] >> nth=0', 'Click a security group row to open its settings panel.', 'tl'),
])

SHOTS['aws-sg'] = dict(alt='The security group settings panel', marks=[
    m('#sgov .sgh', 'The group, its Terraform address and its validation status.', 'tl', off=(14, 14)),
    m('#sgov .sgb h4 >> nth=0', 'Settings: group name, description, VPC and region.', 'tl'),
    m('#sgov .sgb table >> nth=0', 'Inbound rules: protocol, port and source. Anything open to 0.0.0.0/0 on a port other than 80 or 443 is marked "open to the internet".', 'tl'),
    m('#sgov .sgb table >> nth=1', 'Outbound rules: what the group lets resources send out.', 'tl'),
    m('#sgov .sgb .kvr >> nth=-1', 'Attached to: the resources using this group. An EC2 row links to its Servers page.', 'tl'),
    m('#sged', 'Edit in diagram: jumps to the group on the Architecture tab. Esc or a click outside closes the panel.', 'tl'),
])

SHOTS['aws-export'] = dict(alt='The offline export dialog', marks=[
    m(['text=Providers in this project', 'text=hashicorp/aws'], 'The providers this project needs (here hashicorp/aws).', 'tl'),
    m(['text=Computers the zip should work on', 'text=Linux (ARM)'], 'Tick every kind of computer the zip must work on. Each one adds about 100 MB or more per provider.', 'tl'),
    m('button:has-text("Download providers")', 'Download providers: fetches the plugins once (needs Terraform and internet). Then a Download zip button appears.', 'tl'),
    m('button:has-text("Close")', 'Close the dialog.', 'tl'),
])

SHOTS['aws-import'] = dict(alt='The Import project dialog', marks=[
    m('text=Makes a new project', 'Import always makes a new project, so nothing you already have is overwritten.', 'tl'),
    m(['text=Drop a file here', 'text=A diagram file'], 'Drop a file here. It can be a diagram file (.orca.json), a zip from Export or the offline export, or Terraform (.tf).', 'tl'),
    m('button:has-text("Choose file")', 'Or choose the file with this button. Next you give the new project a name.', 'tl'),
    m('button:has-text("Cancel")', 'Cancel closes the dialog.', 'tl'),
])

SHOTS['servers'] = dict(alt='The Servers list', marks=[
    m('#serverhome', 'Back to the home page.', 'tl'),
    m('table.t', 'Every EC2 instance in your AWS projects. State is "not applied" until you Apply the project; the Address appears once it exists.', 'tl'),
    m('button:text-is("Open") >> nth=0', 'Open: the page for one server.', 'tl'),
])

SHOTS['server'] = dict(alt='One server page', marks=[
    m('#srvall', 'Back to the list of servers.', 'tl'),
    m('#sv-user', 'Login user. Amazon Linux uses ec2-user; Ubuntu uses ubuntu.', 'tl'),
    m('#sv-pick', 'Choose key file: pick your .pem (or drop it on the box). A key made by Orcastrator is filled in for you.', 'tl'),
    m('summary:has-text("Use a file by its path")', 'Use a file by its path instead: the file is only handed to ssh and never copied.', 'tl'),
    m('#sv-host', 'Address override. Leave it empty to use the instance\'s public IP.', 'tl'),
    m('#sv-test', 'Test connection: runs a harmless ssh command to check the key, the address and port 22.', 'tl'),
    m('#sv-install', 'Install Docker: installs Docker on the server if it is not there yet.', 'tl'),
    m('#sv-orca', 'Add to Orca: manage this server\'s containers, images and volumes from the Orca page.', 'tl'),
    m('#sv-cmd', 'Console: type one command and press Run. Each command runs over ssh on the server.', 'tl'),
    m('.chip >> nth=0', 'Quick commands: click one to fill the box.', 'tl'),
])

SHOTS['orca-setup'] = dict(alt='Orca before its one-time setup', marks=[
    m('#orcahome', 'Back to the home page.', 'tl'),
    m('#orcasrv', 'Servers ›: opens the Servers page (the number is how many servers you have). Back returns to Orca.', 'tl'),
    m('button:has-text("Set up Orca")', 'Set up Orca: first time only. It creates a private Python environment and installs the panel\'s packages there.', 'tl'),
])

SHOTS['orca-dash'] = dict(alt='The Orca dashboard', marks=[
    m(['a.nav >> nth=0', 'a.nav >> nth=7'], 'Menu: Dashboard, Containers, Images, Volumes, Networks, Stacks, System and Settings.', 'tr'),
    m('select >> nth=0', 'Host: choose which Docker host you are looking at. Servers you added with Add to Orca appear here.', 'bl'),
    m(['text=Running >> nth=0', 'text=Reclaimable >> nth=0'], 'Counters: running containers, images, stopped containers and how much space can be cleaned up.', 'bl'),
    m('text=Open containers', 'Open containers: shortcut to the Containers page.', 'bl'),
    m('text=BUSIEST CONTAINERS', 'The busiest containers by CPU and memory.', 'tl'),
    m('text=LIVE EVENTS', 'Live events from Docker (containers starting, stopping and so on).', 'tl'),
])

SHOTS['orca-containers'] = dict(alt='The Orca containers list', marks=[
    m('input[placeholder^="Search"]', 'Search by name, image or ID.', 'tl'),
    m('select >> nth=1', 'Filters: by status, image or network.', 'tl'),
    m('button:has-text("Run container")', 'Run container: start a new container from an image (name, ports, volumes, environment).', 'bl'),
    m('button:has-text("Prune stopped")', 'Prune stopped: delete all stopped containers.', 'bl'),
    m('a:has-text("http://localhost:3000")', 'Port link: a published port shows its full address. Click to open it, or use the copy button next to it.', 'tl'),
    m('tr:has-text("shop-db-1") button:has-text("Stop")', 'Start or Stop the container. The ⋯ menu has restart, remove and more.', 'tl'),
    m('tr:has-text("old-worker") input', 'Tick boxes to act on several containers at once.', 'tl'),
])

SHOTS['orca-detail'] = dict(alt='A container\'s detail page', marks=[
    m('text=Overview >> nth=0', 'Tabs: Overview, Logs, Terminal, Stats, Files and Inspect.', 'tl'),
    m('button:has-text("Restart")', 'Restart, Stop, Rename, Commit (save the container as a new image) and Remove.', 'tl'),
    m('text=NETWORK & PORTS', 'Network and ports: published ports as links you can open.', 'tl'),
    m('text=MOUNTS', 'Mounts: the volumes and folders attached to the container.', 'tl'),
])

SHOTS['orca-images'] = dict(alt='The Orca images page', marks=[
    m('button:has-text("Pull image")', 'Pull image: download an image from a registry.', 'bl'),
    m('button:has-text("Build")', 'Build: make an image from a Dockerfile.', 'bl'),
    m('button:has-text("Prune")', 'Prune: remove unused images.', 'bl'),
    m('tr:has-text("nginx") button:has-text("Run")', 'Run: start a container from this image.', 'tl'),
])

SHOTS['orca-stacks'] = dict(alt='The Orca stacks page', marks=[
    m('button:has-text("New stack")', 'New stack: paste a Compose file, check it and deploy it.', 'bl'),
    m('text=docker compose', 'This banner shows when the Docker Compose plugin is missing. The Requirements page explains how to install it.', 'tl'),
    m('text=shop >> nth=0', 'A stack found from its containers, with how many services are running.', 'tl'),
])

SHOTS['loom-start'] = dict(alt='Loom before a repository is open', marks=[
    m('loom|#path', 'Path or link: type a local folder, or paste a GitHub address such as https://github.com/owner/repo.', 'tl'),
    m('loom|button:has-text("Browse")', 'Browse: a folder picker, so you do not have to type the path. Clone copies a repository from GitHub.', 'tl'),
    m('loom|.btn:text-is("Open")', 'Open the repository.', 'tl'),
    m('loom|#ghb', 'Login with GitHub: one login for pull requests, Actions, issues and releases. GitHub shows the app name "Loom by Echo404".', 'tl'),
    m('loom|#helpb', 'Help: Loom\'s own quick reference (or press ?).', 'tl'),
    m('loom|#dkr', 'Docker projects: Loom lists folders with a Dockerfile or Compose file. ↻ scans again.', 'tl'),
])

SHOTS['loom-repo'] = dict(alt='Loom with a repository open', marks=[
    m('loom|#path', 'The open repository.', 'tl'),
    m('loom|text=BRANCHES', 'Branches: click one to switch. Type a name and press + to create a branch.', 'tl'),
    m('loom|text=FILES', 'Changed files. + stages a file, − unstages it. In a diff you can also stage single hunks or lines.', 'tl'),
    m('loom|button:text-is("Diff")', 'Views: Diff, Graph, Tree, Reflog and Compare; then Sync, Pull requests, Branches, Rebase and Workspace; then GitHub Actions, Issues, Releases, History and Stashes.', 'tl'),
    m('loom|textarea#msg', 'Write the commit message here.', 'tl'),
    m('loom|button:text-is("Add all")', 'Add all stages everything. Commit saves the staged changes (after a secret scan).', 'tl'),
    m(['loom|button:text-is("Fetch")', 'loom|button:text-is("Pull")'], 'Fetch and Pull bring changes in from the remote.', 'tl'),
    m('loom|button:text-is("Push") >> nth=0', 'Push sends your commits to the remote. Sync pulls, then pushes.', 'tl'),
    m('loom|#rurl', 'Remote (HTTPS). Without a GitHub login you can paste a token here; it is used for that one push only and never saved.', 'tl'),
    m('loom|text=COMMAND FEED', 'Command feed: every git command Loom runs is shown here.', 'tl'),
])

SHOTS['loom-graph'] = dict(alt='Loom commit graph', marks=[
    m('loom|button:text-is("Graph")', 'The Graph tab.', 'tl'),
    m('loom|text=Merge branch', 'Each line is a commit; coloured lines show branches and merges.', 'tl'),
])

SHOTS['requirements'] = dict(alt='The Requirements page', marks=[
    m('#reqhome', 'Back to the home page.', 'tl'),
    m('#reqagain', 'Check again: look at this computer again after you install something.', 'tl'),
    m('#rqfam', 'Commands for: choose your system (Debian/Ubuntu/Kali, Fedora, Arch, macOS, Windows).', 'tl'),
    m('text="Missing" >> nth=0', 'Missing or found: the state of each tool and what it is needed for.', 'tl'),
    m('.rq-copy >> nth=0', 'Copy: copies the install command. Orcastrator never runs it for you.', 'tl'),
])
