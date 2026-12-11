/* Requirements: what Orcastrator needs on this computer, and how to install what is missing.
   /requirements          every tool, missing ones first
   /requirements/<id>     the same page with one tool highlighted (this is where the links from other pages go)
   The checks run in the Orcastrator server (orca/requirements.py); the browser only shows them.
   Other pages use reqLink(id) for a small link and reqBanner(ids, text) for a warning that appears only when something is missing. */
const RQ = { data: null, focus: "", fam: "" };

const rqName = { ok: "Installed", miss: "Missing", opt: "Optional", auto: "Set up by Orca" };

async function reqLoad(force) {
  if (!RQ.data || force) RQ.data = await api("GET", "/requirements");
  return RQ.data;
}

/* a small link to the page, for a message that says something is missing */
const reqLink = (id, label) => el("button", { class: "lnk rq-link", onclick: () => requirementsView(id) }, label || "Open Requirements ›");

/* a warning bar for the given tool ids; resolves to null when all of them are installed (or the check fails) */
async function reqBanner(ids, text) {
  try {
    const d = await reqLoad(true);
    const miss = d.items.filter(i => ids.includes(i.id) && !i.found);
    if (!miss.length) return null;
    return el("div", { class: "rq-banner", role: "status" },
      el("span", {}, text || "Missing on this computer: " + miss.map(i => i.name).join(", ") + "."),
      reqLink(miss[0].id));
  } catch { return null; }
}

function rqBlock(cmds) {
  const pre = el("pre", { class: "rq-cmd" }); pre.textContent = cmds.join("\n");
  const copy = el("button", { class: "rq-copy", onclick: async () => {
    try { await navigator.clipboard.writeText(cmds.filter(c => !c.startsWith("#")).join("\n")); toast("Copied"); }
    catch { toast("Select the text and copy it"); }
  } }, "Copy");
  return el("div", { class: "rq-block" }, pre, copy);
}

function rqHow(it, sys) {
  const ins = it.install, all = { ...ins.other, [sys.family]: ins.commands };
  const cmds = all[RQ.fam] || [];
  const box = el("div", { class: "rq-how" });
  if (cmds.length) box.append(el("div", { class: "rq-h" }, "Install on " + (sys.labels[RQ.fam] || RQ.fam)), rqBlock(cmds));
  else box.append(el("div", { class: "rq-h" }, "No ready-made command for " + (sys.labels[RQ.fam] || "this system") + "."));
  if (ins.manual) box.append(el("details", {}, el("summary", {}, "Manual install (any Linux, no sudo)"), rqBlock(ins.manual)));
  if (ins.note) box.append(el("p", { class: "mut rq-note" }, ins.note));
  if (ins.links.length) box.append(el("div", { class: "rq-links" }, ...ins.links.map(l => el("a", { href: l.url, target: "_blank", rel: "noopener noreferrer" }, l.label + " ↗"))));
  if (it.action) box.append(el("button", { class: "primary", onclick: () => { if (it.action.go === "orca") orcaView(); } }, it.action.label));
  return box;
}

function rqItem(it, sys) {
  const kind = it.found ? "ok" : it.level === "optional" ? "opt" : it.level === "auto" ? "auto" : "miss";
  const row = el("div", { class: "rq-item " + kind + (RQ.focus === it.id ? " focus" : ""), id: "rq-" + it.id },
    el("div", { class: "rq-head" },
      el("span", { class: "st " + (kind === "ok" ? "ok" : "wn") }, rqName[kind]),
      el("b", {}, it.name),
      it.version ? el("span", { class: "mono mut" }, it.version) : ""),
    el("div", { class: "rq-need" }, "Needed for ", ...it.needed_for.map(n => el("span", { class: "rq-chip" }, n))));
  if (it.detail) row.append(el("div", { class: "mut rq-detail" }, it.detail));
  if (RQ.focus === it.id && it.found) row.append(el("div", { class: "rq-now" }, "This is installed now. Go back to what you were doing; if it still shows the old message, reopen that page."));
  if (!it.found) row.append(rqHow(it, sys));
  return row;
}

function rqDraw(body) {
  const d = RQ.data, sys = d.system;
  if (!RQ.fam) RQ.fam = sys.family;
  const order = { miss: 0, opt: 1, auto: 2, ok: 3 };
  const kindOf = it => it.found ? "ok" : it.level === "optional" ? "opt" : it.level === "auto" ? "auto" : "miss";
  const items = [...d.items].sort((a, b) => (RQ.focus === a.id ? -1 : RQ.focus === b.id ? 1 : 0) || order[kindOf(a)] - order[kindOf(b)]);
  const s = d.summary;
  const sel = el("select", { id: "rqfam", "aria-label": "Show install commands for", onchange: e => { RQ.fam = e.target.value; rqDraw(body); } },
    ...Object.entries({ ...sys.labels, linux: "Other Linux" }).map(([k, v]) => el("option", { value: k, selected: k === RQ.fam }, v)));
  body.replaceChildren(el("div", { class: "rq-wrap" },
    el("h1", { class: "sv-h" }, "Requirements"),
    el("p", { class: "mut rq-sub" }, "What Orcastrator needs on this computer. It only checks: it never installs anything. This computer: ", el("b", {}, sys.name), "."),
    el("div", { class: "rq-sum" },
      el("span", { class: "st " + (s.missing_features ? "wn" : "ok") }, s.missing_features ? s.missing_features + " missing" : "All set"),
      el("span", { class: "mut" }, `${s.found} of ${s.total} found` + (s.missing_optional ? ` · ${s.missing_optional} optional` : "")),
      el("span", { class: "sp" }), el("label", { class: "mut" }, "Commands for ", sel)),
    ...items.map(it => rqItem(it, sys))));
  const f = RQ.focus && document.getElementById("rq-" + RQ.focus);
  if (f) f.scrollIntoView({ block: "center" });
}

async function requirementsView(focus) {
  show("reqv");
  const g = id => document.getElementById(id);
  RQ.focus = typeof focus === "string" ? focus : "";
  g("reqhome").onclick = goHome;
  g("reqagain").onclick = () => requirementsView(RQ.focus);
  if (typeof tsw === "function") g("reqth").replaceChildren(tsw());
  const body = g("reqbody");
  body.innerHTML = `<div class="rq-wrap"><p class="mut">Checking this computer…</p></div>`;
  try { await reqLoad(true); }
  catch (e) { body.innerHTML = `<div class="rq-wrap"><div class="ac"><h4>Could not check</h4><div class="mut">${srvEsc(e.message || e)}</div></div></div>`; return; }
  const s = RQ.data.summary;
  g("reqpill").textContent = s.missing_features ? s.missing_features + " missing" : "all set";
  g("reqpill").className = "pill " + (s.missing_features ? "warn" : "ok");
  rqDraw(body);
}

/* Orca runs in a frame. Its own pages (the Stacks warning, "Cannot reach the Docker host") ask us to open this page
   by sending { orcaRequirements: "<tool id>" }. Only the Orca frame is believed. */
addEventListener("message", e => {
  const f = document.querySelector("#orcabody iframe");
  if (!f || e.source !== f.contentWindow || !e.data || typeof e.data.orcaRequirements !== "string") return;
  if (/^[a-z][a-z0-9-]{0,40}$/.test(e.data.orcaRequirements)) requirementsView(e.data.orcaRequirements);
});