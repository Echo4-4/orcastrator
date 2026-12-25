/* Golden path: "New web service" on the AWS projects page. Ask four things, show everything that will be made and the
   main costs, and only then create the project. Nothing is applied to AWS here. */
"use strict";
const GP = { info: null };

function gpDialog() {
  const box = $("#box");
  const name = el("input", { placeholder: "shop-api", maxlength: "32", spellcheck: "false", "aria-label": "Service name" });
  const repo = el("input", { placeholder: "acme/shop (optional)", spellcheck: "false", "aria-label": "GitHub repository" });
  const db = el("input", { type: "checkbox", id: "gp-db" });
  let size = "small";
  const sizes = el("div", { class: "gp-sizes", role: "radiogroup", "aria-label": "Size" }, ...Object.entries(GP.info.sizes).map(([k, v]) =>
    el("button", { type: "button", role: "radio", "aria-checked": String(k === size), class: "gp-size" + (k === size ? " on" : ""), onclick: e => {
      size = k; sizes.querySelectorAll(".gp-size").forEach(b => { b.classList.toggle("on", b === e.currentTarget); b.setAttribute("aria-checked", String(b === e.currentTarget)); });
    } }, el("b", {}, v.label), el("span", {}, v.blurb), el("small", {}, `${v.count} × ${v.instance}${""}`))));
  const out = el("div", { class: "gp-out" });
  const region = (S.g && S.g.settings && S.g.settings.region) || "us-east-1";
  const body = () => ({ name: name.value.trim(), repo: repo.value.trim(), size, database: db.checked, region });
  const previewBtn = el("button", { class: "primary", type: "button", onclick: async () => {
    previewBtn.disabled = true; out.replaceChildren(el("p", { class: "muted" }, "Working it out…"));
    try { gpShow(out, await api("POST", "/golden/preview", body()), body()); }
    catch (e) { out.replaceChildren(el("div", { class: "issue error" }, e.message || String(e))); }
    finally { previewBtn.disabled = false; }
  } }, "Show what will be made");
  box.classList.add("gp-box");
  box.replaceChildren(el("h3", { style: "margin-top:0" }, "New web service"),
    el("p", { class: "muted", style: "margin-top:0" }, "A container behind a load balancer, with logs, a health check and alarms, set up safely. You see everything and the main costs before anything is created, and nothing reaches AWS until you Plan and Apply."),
    el("div", { class: "gp-form" },
      el("div", { class: "f" }, el("label", {}, "Name"), name, el("small", { class: "muted" }, "Lowercase letters, digits and hyphens.")),
      el("div", { class: "f" }, el("label", {}, "GitHub repository"), repo, el("small", { class: "muted" }, "Where the app and infrastructure go. You can link it later."))),
    el("div", { class: "f" }, el("label", {}, "Size"), sizes),
    el("label", { class: "gp-check", for: "gp-db" }, db, " It needs a database (Postgres)"),
    el("div", { class: "row", style: "margin-top:12px" }, previewBtn, el("span", { style: "flex:1" }), el("button", { type: "button", onclick: () => { box.classList.remove("gp-box"); closeDlg(); } }, "Cancel")),
    out);
  $("#dlg").style.display = "flex";
  name.focus();
}

function gpShow(out, p, body) {
  const money = n => "$" + n.toFixed(2);
  const warn = p.analysis.issues.filter(i => i.sev === "warn"), err = p.analysis.issues.filter(i => i.sev === "error");
  const files = el("div", { class: "gp-files" }, ...p.files.map(f => el("details", {}, el("summary", {}, f.path, el("small", { class: "muted" }, ` · ${f.text.split("\n").length} lines`)), el("pre", {}, f.text))));
  const create = el("button", { class: "primary", type: "button", disabled: err.length > 0, onclick: async () => {
    create.disabled = true; create.textContent = "Creating…";
    try {
      const r = await api("POST", "/golden/create", { ...body, confirm: p.analysis.hash });
      $("#box").classList.remove("gp-box"); closeDlg(); await refreshProjects();
      toast(`Created the project “${r.project.name}”. Nothing is in AWS yet: review it, then Plan.`, 8000);
      location.assign(`/aws/${r.project.id}/dlv`);
    } catch (e) { create.disabled = false; create.textContent = "Create the project"; fail(e); }
  } }, "Create the project");
  out.replaceChildren(
    el("h4", {}, `Resources (${p.resources.length})`),
    el("div", { class: "gp-scroll" }, el("table", { class: "t" }, el("tr", {}, el("th", {}, "Type"), el("th", {}, "Name"), el("th", {}, "Why")),
      ...p.resources.map(r => el("tr", {}, el("td", { class: "mono" }, r.type), el("td", { class: "mono" }, r.name), el("td", { class: "muted" }, r.why))))),
    el("h4", {}, "Main costs"),
    el("table", { class: "t gp-cost" }, ...p.costs.items.map(c => el("tr", {}, el("td", {}, c.item), el("td", { class: "num" }, money(c.monthly)))),
      el("tr", { class: "tot" }, el("td", {}, "About, per month"), el("td", { class: "num" }, money(p.costs.total)))),
    el("p", { class: "muted gp-note" }, p.costs.note),
    el("h4", {}, `Files (${p.files.length})`), files,
    el("h4", {}, "Good to know"), el("ul", { class: "gp-notes" }, ...p.notes.map(n => el("li", {}, n))),
    ...(warn.length ? [el("p", { class: "muted" }, `${warn.length} warning(s): ` + warn.map(i => i.msg).join(" "))] : []),
    ...(err.length ? [el("div", { class: "issue error" }, err.map(i => i.msg).join(" "))] : []),
    el("div", { class: "row", style: "margin-top:12px" }, create, el("span", { class: "muted", style: "margin-left:10px" }, "Saves the project only. You review it, then Plan and Apply, or Propose change.")));
  out.scrollIntoView({ behavior: "smooth", block: "start" });
}

const _gpHub0 = hub;
hub = async function () {
  await _gpHub0.apply(this, arguments);
  const at = document.querySelector("#hubin .cd.newp");
  if (!at || document.getElementById("gp-card")) return;
  at.after(el("div", { class: "cd newp gp-card", id: "gp-card", style: "--c:#FF9900" },
    el("div", { class: "gp-head" }, el("div", {}, el("b", {}, "New web service"),
      el("div", { class: "muted" }, "Name, repo, size, database: get the infrastructure, Dockerfile, workflow, health check, logs and alarms with safe defaults.")),
      el("button", { class: "primary", type: "button", onclick: async () => {
        try { GP.info = GP.info || await api("GET", "/golden"); gpDialog(); } catch (e) { fail(e); } } }, "Start…"))));
};
