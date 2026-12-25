/* Generated from tools/help_shots/spec.py: python3 tools/help_shots/build_text.py */
const HELP_SHOTS = {
 "home": {
  "alt": "The Orcastrator home page",
  "marks": [
   "Home: this overview page. Every page has a Home button that brings you back here.",
   "AWS: your AWS projects (draw infrastructure, get Terraform).",
   "Servers: the EC2 instances from your AWS projects, which you can reach over SSH.",
   "Azure and GCP: greyed out with a \"Soon\" tag. They are not available yet.",
   "Orca: the Docker control panel (containers, images, volumes, networks, stacks).",
   "Loom: the built-in Git and GitHub screen.",
   "Requirements: checks which programs this computer has. The small number is how many are missing.",
   "Help: this documentation.",
   "Search box (Ctrl or Cmd + K): jump to a project, Orca, Loom or Requirements by typing its name.",
   "Light / Dark switch. The choice is remembered and every page follows it.",
   "Status strip: whether Terraform is installed and its version, plus your project, resource and issue counts.",
   "Tool cards. Click Open on a card to enter that tool.",
   "Your projects with their status. Open continues a project; Delete removes the local files (real AWS resources are not touched)."
  ]
 },
 "soon": {
  "alt": "Azure and Google Cloud shown as coming soon",
  "marks": [
   "The Azure and GCP sidebar entries are locked and tagged \"Soon\". Clicking them does nothing yet.",
   "The Azure card (Cloud provider, \"Coming Soon\"). Hovering shows \"Azure integration coming in v2.0.\"",
   "The Google Cloud card (Cloud provider, \"Coming Soon\"). Hovering shows \"GCP integration coming in v2.0.\""
  ]
 },
 "aws-projects": {
  "alt": "The AWS projects page",
  "marks": [
   "Back to the home page.",
   "Name for the new project. Type several names separated by commas to create several projects at once.",
   "Blank canvas: start with nothing and drag resources in yourself.",
   "Public web server: a VPC, public subnet, internet gateway, security group and one EC2 instance, ready to adjust.",
   "3-tier VPC: two availability zones with a load balancer, app instances, Postgres, S3 and an IAM role.",
   "Import project: bring in a diagram file (.orca.json), a zip export or Terraform (.tf). You can also drop a file on this page.",
   "A saved project with its resource count and a status badge (Clean, warnings or errors).",
   "Open: continue working on that project."
  ]
 },
 "aws-canvas": {
  "alt": "The Architecture tab of an AWS project",
  "marks": [
   "Orca: opens the Docker control panel. Your project is saved first.",
   "Switch to another project, or press New to go to the project chooser.",
   "The project name. Edit it to rename the project. \"saved\" means your last change is stored.",
   "AWS region used when the Terraform is generated.",
   "AWS check: confirms your credentials work before you apply.",
   "Tidy re-arranges the diagram neatly. Snapshot saves a restore point (it asks for an optional label). History lists your snapshots, each with a Restore button.",
   "Import brings a project in. Export gives you main.tf, a diagram .json, a zip, or the offline zip.",
   "Project tabs: Overview, Architecture (this page), Resources and Security & IAM.",
   "Resource palette. Click an item (VPC, Subnet, EC2 instance, S3 bucket, RDS...) to add it to the canvas.",
   "A resource on the canvas. Drag it to move it; click it to edit it on the right.",
   "Zoom in, zoom out, and Fit (show the whole diagram).",
   "Side panel with four tabs: Inspect, Code, Issues and Run."
  ]
 },
 "aws-inspector": {
  "alt": "Editing an EC2 instance in the Inspect tab",
  "marks": [
   "The selected resource is outlined in orange.",
   "What you selected: the resource type and its Terraform address.",
   "Name (the Terraform identifier). It must be unique and use letters, numbers and underscores.",
   "Instance type, for example t3.micro.",
   "Create a new SSH key pair: Orcastrator makes the key on this computer; AWS and your Terraform only ever receive the public half.",
   "Public IP: needed to reach the server from the Servers page.",
   "Install Docker on first boot: adds a startup script so Docker is ready on the new instance.",
   "Tags added to the resource in AWS.",
   "Duplicate copies this resource; Delete (next to it) removes it from the diagram."
  ]
 },
 "aws-code": {
  "alt": "The Code tab showing generated Terraform",
  "marks": [
   "The Terraform generated from your diagram. You can edit it by hand.",
   "Apply code to diagram: redraws the diagram from your edited code. Resources Orcastrator does not model are kept as raw code blocks.",
   "Reset: throw away your edits and show the generated code again.",
   "Replace diagram: use the code in the box as the whole project (for example pasted Terraform)."
  ]
 },
 "aws-issues": {
  "alt": "The Issues tab listing a warning",
  "marks": [
   "Issues tab. It lists problems found while you draw, before you run Terraform.",
   "One finding. Click it to select the resource that caused it and fix it in Inspect. ● is an error, ○ is a warning."
  ]
 },
 "aws-run": {
  "alt": "The Run tab with Terraform buttons",
  "marks": [
   "Shows whether Terraform (or OpenTofu) was found. If not, a link opens the Requirements page.",
   "init: downloads the provider plugins (needs internet, unless you used the offline export).",
   "validate: checks the code for mistakes.",
   "plan: shows what would change in AWS. Nothing is created.",
   "apply: creates or changes the real AWS resources.",
   "destroy: removes the resources this project created.",
   "Run history: earlier init, plan, apply and destroy runs with their output."
  ]
 },
 "aws-overview": {
  "alt": "The Overview tab of a project",
  "marks": [
   "Infrastructure health: the share of resources that pass validation and how many of each service you have.",
   "Counts of EC2 instances, S3 buckets, resources and critical issues.",
   "Findings: the same problems the Issues tab lists. Click one to open that resource.",
   "Resource inventory: a table of the resources in this project."
  ]
 },
 "aws-resources": {
  "alt": "The Resources tab",
  "marks": [
   "Every resource with its service, region, validation status and main setting (size, CIDR, engine...).",
   "Server ›: opens that EC2 instance on the Servers page.",
   "Click a security group row to open its settings panel."
  ]
 },
 "aws-sg": {
  "alt": "The security group settings panel",
  "marks": [
   "The group, its Terraform address and its validation status.",
   "Settings: group name, description, VPC and region.",
   "Inbound rules: protocol, port and source. Anything open to 0.0.0.0/0 on a port other than 80 or 443 is marked \"open to the internet\".",
   "Outbound rules: what the group lets resources send out.",
   "Attached to: the resources using this group. An EC2 row links to its Servers page.",
   "Edit in diagram: jumps to the group on the Architecture tab. Esc or a click outside closes the panel."
  ]
 },
 "aws-export": {
  "alt": "The offline export dialog",
  "marks": [
   "The providers this project needs (here hashicorp/aws).",
   "Tick every kind of computer the zip must work on. Each one adds about 100 MB or more per provider.",
   "Download providers: fetches the plugins once (needs Terraform and internet). Then a Download zip button appears.",
   "Close the dialog."
  ]
 },
 "aws-import": {
  "alt": "The Import project dialog",
  "marks": [
   "Import always makes a new project, so nothing you already have is overwritten.",
   "Drop a file here. It can be a diagram file (.orca.json), a zip from Export or the offline export, or Terraform (.tf).",
   "Or choose the file with this button. Next you give the new project a name.",
   "Cancel closes the dialog."
  ]
 },
 "servers": {
  "alt": "The Servers list",
  "marks": [
   "Back to the home page.",
   "Every EC2 instance in your AWS projects. State is \"not applied\" until you Apply the project; the Address appears once it exists.",
   "Open: the page for one server."
  ]
 },
 "server": {
  "alt": "One server page",
  "marks": [
   "Back to the list of servers.",
   "Login user. Amazon Linux uses ec2-user; Ubuntu uses ubuntu.",
   "Choose key file: pick your .pem (or drop it on the box). A key made by Orcastrator is filled in for you.",
   "Use a file by its path instead: the file is only handed to ssh and never copied.",
   "Address override. Leave it empty to use the instance's public IP.",
   "Test connection: runs a harmless ssh command to check the key, the address and port 22.",
   "Install Docker: installs Docker on the server if it is not there yet.",
   "Add to Orca: manage this server's containers, images and volumes from the Orca page.",
   "Console: type one command and press Run. Each command runs over ssh on the server.",
   "Quick commands: click one to fill the box."
  ]
 },
 "orca-setup": {
  "alt": "Orca before its one-time setup",
  "marks": [
   "Back to the home page.",
   "Servers ›: opens the Servers page (the number is how many servers you have). Back returns to Orca.",
   "Set up Orca: first time only. It creates a private Python environment and installs the panel's packages there."
  ]
 },
 "orca-dash": {
  "alt": "The Orca dashboard",
  "marks": [
   "Menu: Dashboard, Containers, Images, Volumes, Networks, Stacks, System and Settings.",
   "Host: choose which Docker host you are looking at. Servers you added with Add to Orca appear here.",
   "Counters: running containers, images, stopped containers and how much space can be cleaned up.",
   "Open containers: shortcut to the Containers page.",
   "The busiest containers by CPU and memory.",
   "Live events from Docker (containers starting, stopping and so on)."
  ]
 },
 "orca-containers": {
  "alt": "The Orca containers list",
  "marks": [
   "Search by name, image or ID.",
   "Filters: by status, image or network.",
   "Run container: start a new container from an image (name, ports, volumes, environment).",
   "Prune stopped: delete all stopped containers.",
   "Port link: a published port shows its full address. Click to open it, or use the copy button next to it.",
   "Start or Stop the container. The ⋯ menu has restart, remove and more.",
   "Tick boxes to act on several containers at once."
  ]
 },
 "orca-detail": {
  "alt": "A container's detail page",
  "marks": [
   "Tabs: Overview, Logs, Terminal, Stats, Files and Inspect.",
   "Restart, Stop, Rename, Commit (save the container as a new image) and Remove.",
   "Network and ports: published ports as links you can open.",
   "Mounts: the volumes and folders attached to the container."
  ]
 },
 "orca-images": {
  "alt": "The Orca images page",
  "marks": [
   "Pull image: download an image from a registry.",
   "Build: make an image from a Dockerfile.",
   "Prune: remove unused images.",
   "Run: start a container from this image."
  ]
 },
 "orca-stacks": {
  "alt": "The Orca stacks page",
  "marks": [
   "New stack: paste a Compose file, check it and deploy it.",
   "This banner shows when the Docker Compose plugin is missing. The Requirements page explains how to install it.",
   "A stack found from its containers, with how many services are running."
  ]
 },
 "loom-start": {
  "alt": "Loom before a repository is open",
  "marks": [
   "Path or link: type a local folder, or paste a GitHub address such as https://github.com/owner/repo.",
   "Browse: a folder picker, so you do not have to type the path. Clone copies a repository from GitHub.",
   "Open the repository.",
   "Login with GitHub: one login for pull requests, Actions, issues and releases. GitHub shows the app name \"Loom by Echo404\".",
   "Help: Loom's own quick reference (or press ?).",
   "Docker projects: Loom lists folders with a Dockerfile or Compose file. ↻ scans again."
  ]
 },
 "loom-repo": {
  "alt": "Loom with a repository open",
  "marks": [
   "The open repository.",
   "Branches: click one to switch. Type a name and press + to create a branch.",
   "Changed files. + stages a file, − unstages it. In a diff you can also stage single hunks or lines.",
   "Views: Diff, Graph, Tree, Reflog and Compare; then Sync, Pull requests, Branches, Rebase and Workspace; then GitHub Actions, Issues, Releases, History and Stashes.",
   "Write the commit message here.",
   "Add all stages everything. Commit saves the staged changes (after a secret scan).",
   "Fetch and Pull bring changes in from the remote.",
   "Push sends your commits to the remote. Sync pulls, then pushes.",
   "Remote (HTTPS). Without a GitHub login you can paste a token here; it is used for that one push only and never saved.",
   "Command feed: every git command Loom runs is shown here."
  ]
 },
 "loom-graph": {
  "alt": "Loom commit graph",
  "marks": [
   "The Graph tab.",
   "Each line is a commit; coloured lines show branches and merges."
  ]
 },
 "requirements": {
  "alt": "The Requirements page",
  "marks": [
   "Back to the home page.",
   "Check again: look at this computer again after you install something.",
   "Commands for: choose your system (Debian/Ubuntu/Kali, Fedora, Arch, macOS, Windows).",
   "Missing or found: the state of each tool and what it is needed for.",
   "Copy: copies the install command. Orcastrator never runs it for you."
  ]
 }
};
