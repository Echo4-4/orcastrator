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
