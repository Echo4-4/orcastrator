/* Help: /help and /help/<section>. Step text is here; screenshot descriptions come from help-shots.js. */
const HELP = [
  ["start", "Getting started", "Run python3 orcastrator.py and your browser opens the app. Home is the starting point for every tool.",
    ["Pick a tool from the sidebar.", "If something is marked missing, open Requirements and install it."], ["home"]],
  ["aws", "AWS", "Draw AWS infrastructure and get real Terraform. Edit the Terraform and the diagram follows.",
    ["Create or import a project.", "Add resources to the canvas and set them in the inspector.", "Check Issues, read the code, then Run.", "Export the project to use it without internet."],
    ["aws-projects", "aws-canvas", "aws-inspector", "aws-code", "aws-issues", "aws-run", "aws-overview", "aws-resources", "aws-sg", "aws-export", "aws-import"]],
  ["connect", "Connect AWS (no CLI)", "You don't need the AWS CLI. Orcastrator has no AWS login of its own: when you press Run, Terraform reads your access key from a file on this computer (or from environment variables).",
    ["Sign in to the AWS web console. Open IAM, then Users, and create a user for Orcastrator. Don't use the root account.",
     "Give the user permissions for what you will build (for example EC2, VPC, S3, RDS, IAM). AdministratorAccess works but is very broad.",
     "Open the user, then Security credentials, then Create access key. Choose Command Line Interface (the key works without the CLI). Save the secret now: it is shown only once.",
     "Create the credentials file shown below and paste in your two values.",
     "In your project, click an empty spot on the canvas. Leave AWS profile empty to use [default], or type the name of another profile. Pick the region at the top.",
     "Press Run and make a plan. A plan that finishes without a credentials error means you are connected, and it creates nothing in AWS.",
     "The AWS check button needs the CLI. Without it, it only says the CLI is not installed, which is fine."],
    ["aws-canvas"], [
     ["Linux and macOS", "mkdir -p ~/.aws\nnano ~/.aws/credentials\nchmod 600 ~/.aws/credentials"],
     ["Windows: the file is %USERPROFILE%\\.aws\\credentials (no .txt ending)", "mkdir %USERPROFILE%\\.aws\nnotepad %USERPROFILE%\\.aws\\credentials."],
     ["Put this in the file", "[default]\naws_access_key_id = YOUR_ACCESS_KEY_ID\naws_secret_access_key = YOUR_SECRET_ACCESS_KEY"],
     ["Or, on Linux and macOS, use variables in the terminal you start Orcastrator from", "export AWS_ACCESS_KEY_ID=YOUR_ACCESS_KEY_ID\nexport AWS_SECRET_ACCESS_KEY=YOUR_SECRET_ACCESS_KEY\npython3 orcastrator.py"],
     ["Keep it safe", "Never put keys in your project or in Git. The file is plain text, so delete or deactivate the key in IAM when you no longer need it. AWS recommends temporary sign-in (IAM Identity Center) over long-lived keys."]]],
  ["servers", "Servers", "Connect to your EC2 servers over SSH.", ["Open a server from the list.", "Choose its key and test the connection.", "Run commands in the console."], ["servers", "server"]],
  ["orca", "Orca", "A Docker panel inside Orcastrator.", ["Set up Orca the first time.", "Use the menu to manage containers, images and stacks."], ["orca-setup", "orca-dash", "orca-containers", "orca-detail", "orca-images", "orca-stacks"]],
  ["loom", "Loom", "Git and GitHub inside Orcastrator.", ["Open a local folder, paste a GitHub address, or clone one.", "Review, stage (even single lines) and commit; the secret scan checks each commit.", "Login with GitHub for pull requests, Actions, issues and releases. GitHub shows the app name \u201cLoom by Echo404\u201d.", "Each tab has its own address, such as /loom/actions. Press ? inside Loom for its own help."], ["loom-start", "loom-repo", "loom-graph"]],
  ["requirements", "Requirements", "What this computer needs, and how to install what is missing.", ["Missing tools are listed first.", "Copy the install command, run it, then press Check again."], ["requirements"]],
  ["azure", "Azure", "Coming soon. There is nothing to set up yet.", [], ["soon"]],
  ["gcp", "Google Cloud", "Coming soon. There is nothing to set up yet.", [], ["soon"]],
];

function helpView(id) {
  const sec = HELP.find(s => s[0] === id) || HELP[0], [key, title, intro, steps, shots, blocks = []] = sec;
  show("helpv");
  document.getElementById("helphome").onclick = goHome;
  if (typeof tsw === "function") document.getElementById("helpth").replaceChildren(tsw());
  const nav = el("nav", { class: "hp-nav" }, ...HELP.map(s => el("button", { class: s[0] === key ? "on" : "", onclick: () => helpView(s[0]) }, s[1])));
  const main = el("div", { class: "hp-main" }, el("h3", {}, title), el("p", {}, intro),
    el("ol", {}, ...steps.map(t => el("li", {}, t))),
    ...blocks.flatMap(([h, t]) => [el("h4", {}, h), el(h === "Keep it safe" ? "p" : "pre", {}, t)]),
    ...shots.map(n => el("figure", {},
      el("a", { href: "/static/help/" + n + ".png", target: "_blank", rel: "noopener" }, el("img", { src: "/static/help/" + n + ".png", alt: HELP_SHOTS[n].alt, loading: "lazy" })),
      el("figcaption", {}, HELP_SHOTS[n].alt),
      el("ol", { class: "hp-marks" }, ...HELP_SHOTS[n].marks.map(t => el("li", {}, t))))));
  document.getElementById("helpbody").replaceChildren(nav, main);
  main.scrollTop = 0;
}
