/* Delivery tab of an AWS project (/aws/<project>/dlv): where the project's state lives, how changes reach AWS through
   Git, which checks block a change, and its environments. Each part is a card drawn by a function in DLV.cards, so later
   features add a card without touching the others. Uses Orcastrator's globals: S, el, api, toast, fail, TABS2,
   renderAws0, setTab, escH. */
const DLV = { cards: [], job: null, timer: null };

/* the tab itself */
TABS2.push(["dlv", "Delivery"]);
const dlvPrevRender = renderAws0;
renderAws0 = function (v) {
  if (S.atab !== "dlv") return dlvPrevRender(v);
  v.replaceChildren(el("div", { class: "dlv" }, ...DLV.cards.map(c => {
    const box = el("section", { class: "ac dv-card", id: "dv-" + c.id, "aria-labelledby": "dvh-" + c.id },
      el("h3", { id: "dvh-" + c.id }, c.title), el("div", { class: "dv-body" }, el("div", { class: "mut" }, "Loading…")));
    Promise.resolve().then(() => c.draw(box.querySelector(".dv-body"))).catch(e => box.querySelector(".dv-body").replaceChildren(dvErr(e)));
    return box;
  })));
};

/* small helpers shared by the cards */
const dvErr = e => el("div", { class: "dv-msg bad", role: "alert" }, e.message || String(e));
const dvMsg = (t, kind = "") => el("div", { class: "dv-msg " + kind }, t);
const dvField = (label, input, help) => el("label", { class: "dv-f" }, el("span", {}, label), input, help ? el("small", {}, help) : "");
const dvCopy = text => el("button", { class: "dv-copy", type: "button", onclick: async e => {
  try { await navigator.clipboard.writeText(text); e.target.textContent = "Copied ✓"; setTimeout(() => e.target.textContent = "Copy", 1400); }
  catch { toast("Copy failed: select the text and copy it yourself."); } } }, "Copy");
const dvCode = (text, label) => el("div", { class: "dv-code" }, el("div", { class: "dv-codeh" }, el("span", {}, label || ""), dvCopy(text)),
  el("pre", { tabindex: "0" }, text));
const dvDetails = (summary, ...kids) => el("details", { class: "dv-det" }, el("summary", {}, summary), ...kids);
const dvRedraw = id => { const c = DLV.cards.find(x => x.id === id), b = document.querySelector("#dv-" + id + " .dv-body"); if (c && b) c.draw(b).catch(e => b.replaceChildren(dvErr(e))); };
async function dvDownload(path, name) {
  const r = await rawApi("GET", path);
  if (!r.ok) { const t = await r.text(); let m = t; try { m = JSON.parse(t).error; } catch {} throw new Error(m || r.statusText); }
  const a = el("a", { href: URL.createObjectURL(await r.blob()), download: name }); document.body.append(a); a.click(); a.remove();
}

/* follow a runner job (migrate, plan...) inside a card */
function dvFollow(box, job, done) {
  const log = el("pre", { class: "dv-log", "aria-live": "polite" }), st = el("div", { class: "dv-msg" }, "Running…");
  box.replaceChildren(st, log);
  let since = 0;
  clearInterval(DLV.timer);
  const tick = async () => {
    try {
      const r = await api("GET", `/project/${S.pid}/job?since=${since}`), j = r.job;
      if (!j || j.id !== job.id) return;
      for (const l of j.lines) log.append(el("div", { class: "s-" + l.s }, l.x));
      since = j.total; log.scrollTop = log.scrollHeight;
      if (j.status !== "running") {
        clearInterval(DLV.timer);
        st.className = "dv-msg " + (j.status === "ok" ? "ok" : "bad");
        st.textContent = j.status === "ok" ? "Finished." : "Failed. The log below says why.";
        done && done(j);
      }
    } catch (e) { clearInterval(DLV.timer); st.replaceWith(dvErr(e)); }
  };
  DLV.timer = setInterval(tick, 700); tick();
}

/* ---- State: local or S3 ---- */
DLV.cards.push({ id: "state", title: "Where the state is kept", draw: async body => {
  const d = await api("GET", `/project/${S.pid}/state`), cfg = d.config || { type: "local" };
  const regions = S.schemas.aws?.regions || [S.g.settings.region || "us-east-1"];
  const mode = el("div", { class: "dv-seg", role: "radiogroup", "aria-label": "State location" });
  let want = cfg.type === "s3" ? "s3" : "local";
  const form = el("div", { class: "dv-form" });
  const drawMode = () => {
    mode.replaceChildren(...[["local", "On this computer"], ["s3", "Shared in S3"]].map(([k, l]) =>
      el("button", { type: "button", role: "radio", "aria-checked": String(want === k), class: want === k ? "on" : "", onclick: () => { want = k; drawMode(); } }, l)));
    form.hidden = want !== "s3";
  };
  const bucket = el("input", { value: cfg.bucket || "", placeholder: "my-company-terraform-state", spellcheck: "false", autocomplete: "off" });
  const key = el("input", { value: cfg.key || "", placeholder: `orcastrator/${S.pid}/terraform.tfstate`, spellcheck: "false" });
  const region = el("select", {}, ...regions.map(r => el("option", { value: r, selected: (cfg.region || S.g.settings.region) === r }, r)));
  const kms = el("input", { value: cfg.kms_key_id || "", placeholder: "optional: arn:aws:kms:…:key/… or alias/…", spellcheck: "false" });
  form.append(dvField("Bucket", bucket, "Create it first with the steps below; Orcastrator never creates it."),
    dvField("State key", key, "The path of this project's state in the bucket."), dvField("Region of the bucket", region),
    dvField("KMS key (optional)", kms, "Empty: S3 encrypts with its own key. Locking uses a .tflock file next to the state (use_lockfile)."));
  const save = el("button", { class: "primary", type: "button", onclick: async () => {
    try {
      const r = await api("POST", `/project/${S.pid}/state`, { backend: want === "s3" ? { type: "s3", bucket: bucket.value.trim(), key: key.value.trim(), region: region.value, kms_key_id: kms.value.trim() } : { type: "local" } });
      S.g.settings = r.settings; S.an = r.analysis; toast("State settings saved."); dvRedraw("state");
    } catch (e) { fail(e); } } }, "Save");
  const t = d.tool || {};
  const kids = [
    el("p", { class: "mut" }, "Local state works for one person on one computer. Shared state in S3 lets a team, and the Git workflow, work on the same project safely: it is encrypted, versioned, never public, and locked while a run is writing it."),
    mode, form, el("div", { class: "dv-row" }, save),
  ];
  if (cfg.type === "s3" || want === "s3")
    kids.push(dvMsg((t.ok ? "✓ " : "⚠ ") + (t.note || ""), t.ok ? "ok" : "warn"));
  kids.push(el("div", { class: "dv-kv" },
    el("span", {}, "Now"), el("b", {}, cfg.type === "s3" ? `S3 · s3://${cfg.bucket}/${cfg.key}` : "On this computer (tf/terraform.tfstate)"),
    el("span", {}, "Local state file"), el("b", {}, d.local.exists ? `${d.local.resources} resource(s)` : "none"),
    el("span", {}, "Last used"), el("b", {}, d.initialised_for || "not initialised yet")));
  if (cfg.type === "s3") {
    kids.push(el("h4", {}, "1 · Create the bucket (once)"),
      el("p", { class: "mut" }, "Versioning on, encryption on, every kind of public access blocked, plain-HTTP requests refused. It costs a few cents a month. Run one of these yourself:"),
      dvDetails("With Terraform (recommended)", dvCode(d.setup_terraform, "state-bucket.tf"),
        el("button", { type: "button", onclick: () => dvDownload(`/project/${S.pid}/state/bucket.tf`, "state-bucket.tf").catch(fail) }, "Download state-bucket.tf")),
      dvDetails("With the AWS CLI", ...d.setup_cli.map(s => dvCode(s.cmd, s.what))),
      dvDetails("IAM permissions for this project's state", el("p", { class: "mut" }, "Least privilege for the state object and its lock file. Attach it to the people or roles that run this project."),
        dvCode(JSON.stringify(d.iam_policy, null, 2), "IAM policy")),
      el("h4", {}, "2 · Move the existing state"),
      el("ol", { class: "dv-steps" }, ...d.steps.map(s => el("li", {}, s))));
    const mig = el("div", {});
    const go = el("button", { class: d.needs_migration ? "primary" : "", type: "button", onclick: async () => {
      if (!confirm("Migrate this project's state to S3?\n\nOrcastrator backs up the local state first and checks the copy. Nothing is deleted unless every resource arrives in S3.")) return;
      try { const r = await api("POST", `/project/${S.pid}/state/migrate`); dvFollow(mig, r.job, () => setTimeout(() => dvRedraw("state"), 1500)); } catch (e) { fail(e); } } }, "Migrate state");
    kids.push(el("div", { class: "dv-row" }, go, d.needs_migration ? el("span", { class: "st wn" }, "local state not moved yet") : el("span", { class: "st ok" }, d.local.exists ? "ready" : "nothing to move")), mig,
      dvDetails("Doing it by hand", dvCode(d.manual.join("\n"), "terminal")));
  }
  kids.push(el("h4", {}, "Backups of the local state"),
    d.backups.length ? el("table", { class: "t" }, el("tr", {}, el("th", {}, "Folder"), el("th", {}, "Why"), el("th", {}, "Resources")),
      ...d.backups.slice(0, 8).map(b => el("tr", {}, el("td", { class: "mono" }, "tf/state-backups/" + b.id), el("td", {}, b.reason), el("td", {}, String(b.resources)))))
      : el("div", { class: "mut" }, "No backups yet. Orcastrator makes one before every migration."),
    d.local.exists ? el("div", { class: "dv-row" }, el("button", { type: "button", onclick: async () => {
      try { const r = await api("POST", `/project/${S.pid}/state/backup`); toast("Backed up to tf/state-backups/" + r.backup.id); dvRedraw("state"); } catch (e) { fail(e); } } }, "Back up now")) : "");
  body.replaceChildren(...kids);
  drawMode();
} });

/* ---- Changes through Git: link a repo, propose a change, see checks, plans and deployments ---- */
const dvState = (s, c) => {
  const k = s === "completed" ? (c === "success" ? "ok" : c === "skipped" || c === "neutral" ? "" : "bad") : s === "success" ? "ok" : s === "failure" ? "bad" : s === "none" ? "" : "wn";
  return el("span", { class: "st " + k }, s === "completed" ? (c || "done") : s || "–");
};
const dvLink = (href, text) => href ? el("a", { href, target: "_blank", rel: "noopener noreferrer" }, text) : text;
DLV.cards.push({ id: "git", title: "Changes through Git", draw: async body => {
  const d = await api("GET", `/project/${S.pid}/git`), cfg = d.config || {};
  const kids = [el("p", { class: "mut" }, "Link this project to a GitHub repository. \u201cPropose change\u201d puts the Terraform and the diagram on a new branch and opens a pull request. The generated workflow checks and plans it, and applies it after merge, using GitHub OIDC, so no AWS keys are stored anywhere.")];
  if (!d.login.connected)
    kids.push(el("div", { class: "dv-msg warn" }, "Not logged in to GitHub. ", el("button", { type: "button", onclick: () => loomView() }, "Log in on the Loom page ›")));
  else kids.push(el("div", { class: "dv-msg ok" }, `Logged in to GitHub as ${d.login.login}.`));
  const repo = el("input", { value: cfg.repo || "", placeholder: "owner/infrastructure", spellcheck: "false" });
  const clone = el("input", { value: cfg.clone || "", placeholder: "/home/you/code/infrastructure", spellcheck: "false" });
  const base = el("input", { value: cfg.base || "main", spellcheck: "false" });
  const dir = el("input", { value: cfg.dir || `infra/${S.pid}`, spellcheck: "false" });
  const planR = el("input", { value: cfg.plan_role || "", placeholder: "arn:aws:iam::123456789012:role/orcastrator-…-plan", spellcheck: "false" });
  const applyR = el("input", { value: cfg.apply_role || "", placeholder: "arn:aws:iam::123456789012:role/orcastrator-…-apply", spellcheck: "false" });
  kids.push(el("div", { class: "dv-form" },
    dvField("Repository", repo, "On GitHub, such as acme/infrastructure."),
    dvField("Local clone", clone, "A folder on this computer with a clone of it. Clone it from the Loom page if you don't have one. Your checkout is never changed: Orcastrator works in a separate git worktree."),
    dvField("Base branch", base), dvField("Folder in the repo", dir, "Where this project's main.tf and diagram go."),
    dvField("Plan role (read-only)", planR, "Used for pull requests from this repository. Never for forks."),
    dvField("Apply role", applyR, "Used only after merge, in the protected production environment.")),
    el("div", { class: "dv-row" }, el("button", { class: "primary", type: "button", onclick: async () => {
      try {
        const r = await api("POST", `/project/${S.pid}/git`, { git: { repo: repo.value, clone: clone.value, base: base.value, dir: dir.value, plan_role: planR.value, apply_role: applyR.value } });
        S.g.settings = r.settings; toast("Git settings saved."); dvRedraw("git");
      } catch (e) { fail(e); } } }, "Save")));
  if (cfg.repo) {
    if (!d.clone_ok) kids.push(dvMsg("⚠ " + d.clone_note, "warn"));
    if (!d.remote_state) kids.push(dvMsg("Plan and apply in the workflow need shared state: switch the project to S3 in \u201cWhere the state is kept\u201d. Until then the workflow only checks the format and validates.", "warn"));
    kids.push(el("h4", {}, "Set up AWS once"),
      el("ol", { class: "dv-steps" },
        el("li", {}, "Create GitHub's OIDC provider and the two roles with this Terraform (with an admin profile, by hand). The plan role is read-only and trusted only for this repository's pull requests; the apply role only for its protected environment."),
        el("li", {}, "Paste the two role ARNs above and save."),
        el("li", {}, "In the repository's settings, under Environments, protect \u201cproduction\u201d: required reviewers, and deployments only from the base branch.")),
      dvDetails("AWS roles (Terraform)", dvCode(d.roles_tf, "orcastrator-github-oidc.tf"),
        el("button", { type: "button", onclick: () => dvDownload(`/project/${S.pid}/git/roles.tf`, "orcastrator-github-oidc.tf").catch(fail) }, "Download")),
      dvDetails("The workflow (" + d.workflow_path + ")", dvCode(d.workflow, d.workflow_path)));
    const title = el("input", { placeholder: "What this change does (optional)", maxlength: "120" });
    const note = el("textarea", { rows: "2", placeholder: "Notes for the reviewers (optional)" });
    const out = el("div", {});
    kids.push(el("h4", {}, "Propose change"), el("div", { class: "dv-form" }, dvField("Title", title), dvField("Notes", note)),
      el("div", { class: "dv-row" }, el("button", { class: "primary", type: "button", disabled: !d.login.connected || !d.clone_ok, onclick: async e => {
        e.target.disabled = true; out.replaceChildren(dvMsg("Creating the branch, committing and opening the pull request…"));
        try {
          if (typeof save === "function") await save();
          const r = await api("POST", `/project/${S.pid}/git/propose`, { title: title.value, body: note.value });
          out.replaceChildren(el("div", { class: "dv-msg ok" }, "Pull request opened: ", dvLink(r.proposal.url, "#" + r.proposal.number + " " + r.proposal.title)));
          setTimeout(() => dvRedraw("git"), 2500);
        } catch (x) { out.replaceChildren(dvErr(x)); } finally { e.target.disabled = false; } } }, "Propose change")), out);
    const live = el("div", {}, el("div", { class: "mut" }, d.login.connected ? "Loading pull requests and deployments…" : "Log in to see pull requests and deployments."));
    kids.push(el("h4", {}, "Pull requests, checks and plans"), live);
    if (d.login.connected) api("GET", `/project/${S.pid}/git?live=1`).then(r => {
      if (r.status_error) return live.replaceChildren(dvErr(new Error(r.status_error)));
      const st = r.status || { pulls: [], deployments: [] };
      const prs = st.pulls.length ? el("table", { class: "t" }, el("tr", {}, el("th", {}, "Pull request"), el("th", {}, "State"), el("th", {}, "Checks"), el("th", {}, "Plan"), el("th", {}, "Deployment")),
        ...st.pulls.map(p => el("tr", {},
          el("td", {}, dvLink(p.url, "#" + p.number + " " + p.title)),
          el("td", {}, el("span", { class: "st " + (p.merged ? "ok" : p.state === "open" ? "wn" : "") }, p.merged ? "merged" : p.state)),
          el("td", {}, p.checks ? dvState(p.checks.state) : "–", " ", ...(p.checks?.runs || []).slice(0, 4).map(c => el("small", { class: "mut", style: "display:block" }, dvLink(c.url, c.name + ": " + (c.conclusion || c.status))))),
          el("td", {}, p.plan ? el("span", {}, dvLink(p.plan.url, `+${p.plan.counts.add} ~${p.plan.counts.change} −${p.plan.counts.destroy}`), p.plan.policy?.blocked ? el("span", { class: "st bad", style: "margin-left:6px" }, p.plan.policy.blocked + " blocked") : "") : el("span", { class: "mut" }, "not posted yet")),
          el("td", {}, p.deployment ? el("span", {}, dvState(p.deployment.status, p.deployment.conclusion), " ", dvLink(p.deployment.url, "run ›")) : "–"))))
        : el("div", { class: "mut" }, "No pull requests from Orcastrator for this project yet.");
      const deps = st.deployments.length ? el("table", { class: "t" }, el("tr", {}, el("th", {}, "Commit"), el("th", {}, "Message"), el("th", {}, "Deployment"), el("th", {}, "When")),
        ...st.deployments.map(x => el("tr", {}, el("td", { class: "mono" }, dvLink(`https://github.com/${cfg.repo}/commit/${x.sha}`, x.sha.slice(0, 7))), el("td", {}, x.message),
          el("td", {}, dvState(x.status, x.conclusion), " ", dvLink(x.url, "run ›")), el("td", { class: "mut" }, (x.at || "").replace("T", " ").slice(0, 16)))))
        : el("div", { class: "mut" }, "No deployments yet. They appear here after a pull request is merged.");
      live.replaceChildren(prs, el("h4", {}, "Deployments of " + cfg.base), deps);
    }).catch(e => live.replaceChildren(dvErr(e)));
  }
  body.replaceChildren(...kids);
} });

/* ---- Policy: each warning off / warn / block, scanners, overrides with reasons, history ---- */
const dvReanalyze = () => api("GET", "/project/" + S.pid).then(r => { S.g.settings = r.graph.settings; S.an = r.analysis; }).catch(() => {});
const dvWhen = t => t ? new Date(t * 1000).toLocaleString() : "";
const dvLvl = (val, onchange, label) => el("select", { class: "dv-lvl lv-" + val, "aria-label": label, onchange: e => { e.target.className = "dv-lvl lv-" + e.target.value; onchange(e.target.value); } },
  ...["off", "warn", "block"].map(v => el("option", { value: v, selected: v === val }, v)));
DLV.cards.push({ id: "policy", title: "Policy", draw: async body => {
  const d = await api("GET", `/project/${S.pid}/policy`);
  const lv = { ...d.levels }, sc = { ...d.scanners };
  const blocked = d.findings.filter(f => f.sev === "error"), nodeName = id => d.nodes[id] || id || "the project";
  const kids = [el("p", { class: "mut" }, "Every warning can be off, warn or block. A blocked finding stops Plan, Apply and Propose change here, and fails the plan and apply jobs in the GitHub workflow. Overrides need a written reason; every change is recorded below.")];
  kids.push(blocked.length ? el("div", { class: "dv-msg bad" }, `⛔ ${blocked.length} finding(s) blocked by this project's policy.`) : dvMsg("✓ Nothing is blocked by the policy.", "ok"));
  if (d.findings.length) kids.push(el("table", { class: "t" }, el("tr", {}, el("th", {}, "Finding"), el("th", {}, "Resource"), el("th", {}, "Level"), el("th", {}, "")),
    ...d.findings.map(f => {
      const cell = el("td", {});
      if (f.sev === "error") {
        const reason = el("input", { placeholder: "Why this is acceptable (recorded)", maxlength: "500", "aria-label": "Reason for the override" });
        cell.append(el("details", { class: "dv-ov" }, el("summary", {}, "Allow…"), el("div", { class: "dv-row" }, reason,
          el("button", { type: "button", onclick: async () => {
            try { await api("POST", `/project/${S.pid}/policy/override`, { rule: f.code, target: f.node || "*", reason: reason.value }); toast("Override recorded."); dvRedraw("policy"); dvReanalyze(); }
            catch (e) { fail(e); } } }, "Allow with this reason"))));
      } else if (f.override) cell.append(el("small", { class: "mut" }, `allowed: ${f.override.reason} (${f.override.by})`));
      return el("tr", {}, el("td", {}, f.msg.replace(/ (Blocked by the project's policy\.|Allowed by an override: .*)$/, "")), el("td", { class: "mono" }, nodeName(f.node)),
        el("td", {}, el("span", { class: "st " + (f.sev === "error" ? "bad" : f.policy === "override" ? "ok" : "wn") }, f.sev === "error" ? "blocked" : f.policy === "override" ? "override" : "warn")), cell);
    })));
  if (d.plan_policy && (d.plan_policy.blocked.length || d.plan_policy.warned.length))
    kids.push(el("h4", {}, "Last plan"), el("ul", { class: "dv-steps" },
      ...d.plan_policy.blocked.map(f => el("li", {}, el("span", { class: "st bad" }, "blocked"), " ", el("code", {}, f.address), ": " + f.message)),
      ...d.plan_policy.warned.map(f => el("li", {}, el("span", { class: "st wn" }, "warn"), " ", el("code", {}, f.address), ": " + f.message))));
  const groups = {};
  d.rules.forEach(r => (groups[r.group] = groups[r.group] || []).push(r));
  const reason = el("input", { placeholder: "Needed when you lower a level (recorded)", maxlength: "500" });
  kids.push(el("h4", {}, "Rules"), el("div", { class: "dv-rules" }, ...Object.entries(groups).map(([g, rs]) => el("div", { class: "dv-rgroup" }, el("div", { class: "dv-rgh" }, g),
    ...rs.map(r => el("label", { class: "dv-rule" }, el("span", {}, r.title, r.default === "block" ? el("small", { class: "mut" }, " · blocks by default") : ""), dvLvl(lv[r.code], v => lv[r.code] = v, r.title)))))),
    el("h4", {}, "Scanners"), el("div", { class: "dv-rules" }, el("div", { class: "dv-rgroup" },
      ...Object.keys(sc).map(k => el("label", { class: "dv-rule" }, el("span", {}, k[0].toUpperCase() + k.slice(1), el("small", { class: "mut" }, d.scanners_installed[k] ? " · installed here" : " · not installed here")), dvLvl(sc[k], v => sc[k] = v, k))))),
    el("p", { class: "mut" }, "Off until you turn them on. Set to warn or block, a scanner runs here when it is installed (Run scanners), and in the GitHub workflow, which installs it."),
    el("div", { class: "dv-form" }, dvField("Reason", reason)),
    el("div", { class: "dv-row" },
      el("button", { class: "primary", type: "button", onclick: async () => {
        try { await api("POST", `/project/${S.pid}/policy`, { levels: lv, scanners: sc, reason: reason.value }); toast("Policy saved."); dvRedraw("policy"); dvReanalyze(); }
        catch (e) { fail(e); } } }, "Save policy"),
      el("button", { type: "button", onclick: async e => {
        const out = document.getElementById("dv-scan"); e.target.disabled = true; out.replaceChildren(dvMsg("Scanning…"));
        try {
          const r = await api("POST", `/project/${S.pid}/policy/scan`, {});
          out.replaceChildren(dvMsg(r.notes.join(" ") || "No scanner is turned on.", r.blocked ? "bad" : ""), ...(r.findings.length ? [el("table", { class: "t" },
            el("tr", {}, el("th", {}, "Scanner"), el("th", {}, "Check"), el("th", {}, "Resource"), el("th", {}, "Severity"), el("th", {}, "Level")),
            ...r.findings.slice(0, 200).map(f => el("tr", {}, el("td", {}, f.scanner), el("td", {}, f.url ? dvLink(f.url, (f.id || "") + " " + (f.title || "")) : (f.id || "") + " " + (f.title || "")),
              el("td", { class: "mono" }, f.address || ""), el("td", {}, f.severity || ""), el("td", {}, el("span", { class: "st " + (f.level === "block" ? "bad" : "wn") }, f.level)))))] : []));
        } catch (x) { out.replaceChildren(dvErr(x)); } finally { e.target.disabled = false; } } }, "Run scanners")),
    el("div", { id: "dv-scan" }));
  if (d.overrides.length) kids.push(el("h4", {}, "Overrides in force"), el("table", { class: "t" }, el("tr", {}, el("th", {}, "Rule"), el("th", {}, "Resource"), el("th", {}, "Reason"), el("th", {}, "By"), el("th", {}, "")),
    ...d.overrides.map(o => el("tr", {}, el("td", {}, o.rule), el("td", { class: "mono" }, nodeName(o.target === "*" ? "" : o.target)), el("td", {}, o.reason), el("td", { class: "mut" }, `${o.by} · ${dvWhen(o.time)}`),
      el("td", {}, el("button", { type: "button", onclick: async () => {
        if (!confirm("Revoke this override? The finding will block again.")) return;
        try { await api("POST", `/project/${S.pid}/policy/override/${o.id}/revoke`, {}); dvRedraw("policy"); dvReanalyze(); } catch (e) { fail(e); } } }, "Revoke"))))));
  kids.push(dvDetails(`History (${d.log.length})`, d.log.length ? el("table", { class: "t" }, el("tr", {}, el("th", {}, "When"), el("th", {}, "Who"), el("th", {}, "What")),
    ...d.log.map(x => el("tr", {}, el("td", { class: "mut" }, dvWhen(x.time)), el("td", {}, x.by || ""),
      el("td", {}, x.event === "levels" ? "Levels: " + Object.entries(x.changes).map(([k, [a, b]]) => `${k} ${a} → ${b}`).join(", ") + (x.reason ? `. Reason: ${x.reason}` : "")
        : x.event === "override" ? `Override ${x.rule} on ${nodeName(x.target === "*" ? "" : x.target)}. Reason: ${x.reason}` : `Revoked override ${x.rule} on ${nodeName(x.target === "*" ? "" : x.target)}`))))
    : el("div", { class: "mut" }, "No changes yet. The defaults are in force.")));
  body.replaceChildren(...kids);
} });

/* ---- Environments: dev, staging, production; release, promote the same version, approve production ---- */
const dvShort = v => v ? v.slice(0, 7) : "–";
DLV.cards.push({ id: "envs", title: "Environments", draw: async body => {
  const d = await api("GET", `/project/${S.pid}/envs`), cfg = d.config, items = JSON.parse(JSON.stringify(cfg.items || {}));
  const on = el("input", { type: "checkbox", checked: !!cfg.enabled, id: "dv-env-on" });
  const kids = [el("p", { class: "mut" }, "Dev, staging and production, each with its own state and settings. Release the diagram to dev, then promote the same version to staging and production. Production needs a written approval for each version."),
    el("label", { class: "gp-check", for: "dv-env-on" }, on, " Use environments for this project")];
  const fld = (e, k, ph) => el("input", { value: items[e]?.[k] || "", placeholder: ph || "", spellcheck: "false", "aria-label": `${e} ${k}`, oninput: ev => items[e][k] = ev.target.value.trim() });
  const settings = el("table", { class: "t dv-envset" }, el("tr", {}, el("th", {}, ""), ...d.order.map(e => el("th", {}, e))),
    el("tr", {}, el("td", {}, "Region"), ...d.order.map(e => el("td", {}, fld(e, "region", "us-east-1")))),
    el("tr", {}, el("td", {}, "AWS profile"), ...d.order.map(e => el("td", {}, fld(e, "profile", "default")))),
    el("tr", {}, el("td", {}, "Role to assume"), ...d.order.map(e => el("td", {}, fld(e, "role_arn", "optional")))),
    el("tr", {}, el("td", {}, "Instance type"), ...d.order.map(e => el("td", {}, fld(e, "instance_type", "as drawn")))),
    el("tr", {}, el("td", {}, "Database class"), ...d.order.map(e => el("td", {}, fld(e, "db_instance_class", "as drawn")))),
    el("tr", {}, el("td", {}, "GitHub apply role"), ...d.order.map(e => el("td", {}, fld(e, "apply_role", "default")))));
  kids.push(dvDetails("Settings per environment", el("p", { class: "mut" }, "Use a separate AWS account (profile or role) per environment where you can: names such as the load balancer's are the same in each. Each environment keeps its own state: envs/<environment>/tf here, or orcastrator/<project>/<environment>/terraform.tfstate in the S3 bucket."), settings),
    el("div", { class: "dv-row" }, el("button", { class: "primary", type: "button", onclick: async () => {
      try { await api("POST", `/project/${S.pid}/envs`, { enabled: on.checked, items }); toast("Environments saved."); dvRedraw("envs"); } catch (e) { fail(e); } } }, "Save")));
  if (cfg.enabled) {
    const out = el("div", {});
    const run = async (env, action) => {
      let confirmText;
      if (action === "destroy") { confirmText = prompt(`Destroy everything in ${env}? Type ${S.pid}/${env} to confirm.`); if (!confirmText) return; }
      else if (action === "apply" && !confirm(`Apply version ${dvShort(d.envs[env].pin?.version)} to ${env}?`)) return;
      try { const r = await api("POST", `/project/${S.pid}/envs/${env}/run`, { action, confirm: confirmText }); dvFollow(out, r.job, () => setTimeout(() => dvRedraw("envs"), 800)); } catch (e) { fail(e); }
    };
    const col = env => {
      const x = d.envs[env], pin = x.pin, prev = { staging: "dev", production: "staging" }[env];
      const state = !pin ? el("span", { class: "st" }, "empty") : pin.applied ? el("span", { class: "st ok" }, "running") : x.applied_hash ? el("span", { class: "st wn" }, "older version running") : el("span", { class: "st wn" }, "not applied");
      const box = el("div", { class: "dv-env" + (env === "production" ? " prod" : "") }, el("div", { class: "dv-envh" }, el("b", {}, env), state),
        el("div", { class: "mono dv-ver" }, pin ? "version " + dvShort(pin.version) : "no version yet"),
        pin ? el("div", { class: "mut" }, `${pin.from ? "promoted from " + pin.from : "released"} by ${pin.by} · ${dvWhen(pin.time)}`) : "",
        x.error ? dvMsg(x.error, "bad") : "", x.errors ? dvMsg(`${x.errors} blocking issue(s) in this version`, "bad") : "");
      if (env === "production" && pin) box.append(pin.approval
        ? el("div", { class: "dv-msg ok" }, `Approved by ${pin.approval.by}: ${pin.approval.reason}`)
        : (() => { const r = el("input", { placeholder: "Why this version may go to production (recorded)", maxlength: "500", "aria-label": "Approval reason" });
          return el("div", { class: "dv-approve" }, el("div", { class: "dv-msg warn" }, "Needs approval before Apply."), r,
            el("button", { type: "button", onclick: async () => { try { await api("POST", `/project/${S.pid}/envs/approve`, { version: pin.version, reason: r.value }); toast("Approved."); dvRedraw("envs"); } catch (e) { fail(e); } } }, "Approve this version")); })());
      const btns = el("div", { class: "dv-row" });
      if (env === "dev") btns.append(el("button", { class: "primary", type: "button", onclick: async () => {
        const note = prompt("Release the current diagram to dev. A note for this version (optional):", "");
        if (note === null) return;
        try { await api("POST", `/project/${S.pid}/envs/release`, { note }); toast("Released to dev."); dvRedraw("envs"); } catch (e) { fail(e); } } },
        d.envs.dev.pin && d.envs.dev.pin.version === d.live_version ? "Release again" : "Release diagram"));
      if (prev) btns.append(el("button", { type: "button", disabled: !d.envs[prev].pin?.applied, title: d.envs[prev].pin?.applied ? "" : `Apply a version in ${prev} first`, onclick: async () => {
        try { await api("POST", `/project/${S.pid}/envs/promote`, { from: prev, to: env }); toast(`Promoted to ${env}.`); dvRedraw("envs"); } catch (e) { fail(e); } } }, `Promote from ${prev}`));
      if (pin) btns.append(el("button", { type: "button", onclick: () => run(env, "plan") }, "Plan"),
        el("button", { type: "button", disabled: env === "production" && !pin.approval, onclick: () => run(env, "apply") }, "Apply"),
        el("button", { type: "button", class: "del", onclick: () => run(env, "destroy") }, "Destroy"));
      box.append(btns);
      return box;
    };
    kids.push(el("div", { class: "dv-envs" }, ...d.order.map(col)),
      d.envs.dev.pin && d.envs.dev.pin.version !== d.live_version ? dvMsg("The diagram has changed since the version in dev. Release it to try the change in dev.", "") : "",
      out, el("p", { class: "mut" }, "In GitHub, the workflow applies dev after merge. To promote, open Actions, choose this project's workflow, “Run workflow”, pick staging or production and paste the commit SHA that runs in the environment before. Production waits for the reviewers of its GitHub environment."),
      dvDetails(`History (${d.log.length})`, d.log.length ? el("table", { class: "t" }, el("tr", {}, el("th", {}, "When"), el("th", {}, "Who"), el("th", {}, "What")),
        ...d.log.map(x => el("tr", {}, el("td", { class: "mut" }, dvWhen(x.time)), el("td", {}, x.by || ""),
          el("td", {}, x.event === "release" ? `Released ${dvShort(x.version)} to dev${x.note ? ": " + x.note : ""}` : x.event === "promote" ? `Promoted ${dvShort(x.version)} from ${x.from} to ${x.env}`
            : x.event === "approve" ? `Approved ${dvShort(x.version)} for production: ${x.reason}` : x.event === "run" ? `${x.action} ${x.env} (version ${dvShort(x.version)})` : `Settings (environments ${x.enabled ? "on" : "off"})`))))
        : el("div", { class: "mut" }, "Nothing yet.")));
  }
  body.replaceChildren(...kids);
} });
