/* Moving projects in and out.
   Import project…   a new project from a diagram file (.orca.json), an Orcastrator zip (Export > zip, or the offline zip),
                     or plain Terraform (.tf). Opened from the Import… button next to Export, and from each platform's page.
   Offline export    Export > offline zip: download the Terraform providers once, then export a zip whose `terraform init`
                     needs no internet.
   A zip is read in the browser (only the few small files that matter are unpacked), so even a very large offline zip
   is never uploaded. */
(() => {
const css = document.createElement("style");
css.textContent = `.impdrop{border:2px dashed var(--edge2);border-radius:10px;padding:22px 14px;text-align:center;margin-bottom:12px}
.impdrop.over{border-color:var(--sonar);background:color-mix(in srgb,var(--sonar) 12%,transparent)}
.impdrop small{display:block;margin-top:8px;color:var(--dim)}
.impsum{border:1px solid var(--edge);border-radius:8px;padding:9px 11px;margin-bottom:10px;font-size:12.5px}
.offlog{max-height:170px;overflow:auto;background:var(--abyss);border:1px solid var(--edge);border-radius:6px;padding:7px;margin:8px 0;
  font:11px/1.45 var(--mono);white-space:pre-wrap}
.plat{display:flex;gap:7px;align-items:center;margin:3px 0;font-size:13px}.plat input{width:auto}
.warnbox{border:1px solid #5d4a1f;color:var(--amber);border-radius:8px;padding:7px 10px;margin:8px 0;font-size:12.5px}`;
document.head.append(css);

const MB = n => (n / 1048576 >= 10 ? Math.round(n / 1048576) : (n / 1048576).toFixed(1)) + " MB";
const MAX_TEXT = 6 * 1024 * 1024;
const msgOf = async r => { const t = await r.text(); try { const d = JSON.parse(t); return d.error || d.msg || t; } catch { return t; } };

/* ---------- reading a zip in the browser ---------- */
async function zipEntries(file) {
  const tail = Math.min(file.size, 70000);
  const dv = new DataView(await file.slice(file.size - tail).arrayBuffer());
  let e = -1;
  for (let i = tail - 22; i >= 0; i--) if (dv.getUint32(i, true) === 0x06054b50) { e = i; break; }
  if (e < 0) throw new Error("That does not look like a zip file.");
  let count = dv.getUint16(e + 10, true), cdSize = dv.getUint32(e + 12, true), cdOff = dv.getUint32(e + 16, true);
  if (count === 0xffff || cdSize === 0xffffffff || cdOff === 0xffffffff) {       // zip64: sizes live in a second record
    const li = e - 20;
    if (li < 0 || dv.getUint32(li, true) !== 0x07064b50) throw new Error("That zip file is damaged.");
    const at = Number(dv.getBigUint64(li + 8, true));
    const z = new DataView(await file.slice(at, at + 56).arrayBuffer());
    if (z.getUint32(0, true) !== 0x06064b50) throw new Error("That zip file is damaged.");
    count = Number(z.getBigUint64(32, true)); cdSize = Number(z.getBigUint64(40, true)); cdOff = Number(z.getBigUint64(48, true));
  }
  const cd = await file.slice(cdOff, cdOff + cdSize).arrayBuffer(), v = new DataView(cd), dec = new TextDecoder(), out = [];
  for (let i = 0, p = 0; i < count && p + 46 <= cd.byteLength; i++) {
    if (v.getUint32(p, true) !== 0x02014b50) break;
    const method = v.getUint16(p + 10, true), nl = v.getUint16(p + 28, true), xl = v.getUint16(p + 30, true), cl = v.getUint16(p + 32, true);
    let comp = v.getUint32(p + 20, true), uncomp = v.getUint32(p + 24, true), off = v.getUint32(p + 42, true);
    const name = dec.decode(new Uint8Array(cd, p + 46, nl));
    if (comp === 0xffffffff || uncomp === 0xffffffff || off === 0xffffffff) {
      for (let q = p + 46 + nl, end = q + xl; q + 4 <= end; q += 4 + v.getUint16(q + 2, true)) {
        if (v.getUint16(q, true) !== 1) continue;
        let r = q + 4;
        if (uncomp === 0xffffffff) { uncomp = Number(v.getBigUint64(r, true)); r += 8; }
        if (comp === 0xffffffff) { comp = Number(v.getBigUint64(r, true)); r += 8; }
        if (off === 0xffffffff) { off = Number(v.getBigUint64(r, true)); r += 8; }
      }
    }
    out.push({ name, method, comp, uncomp, off });
    p += 46 + nl + xl + cl;
  }
  return out;
}
async function zipText(file, e) {
  const h = new DataView(await file.slice(e.off, e.off + 30).arrayBuffer());
  if (h.getUint32(0, true) !== 0x04034b50) throw new Error("That zip file is damaged.");
  const start = e.off + 30 + h.getUint16(26, true) + h.getUint16(28, true), raw = file.slice(start, start + e.comp);
  if (e.method === 0) return raw.text();
  if (e.method !== 8) throw new Error("That zip uses a compression this page cannot open. Unzip it and choose the file inside.");
  if (typeof DecompressionStream === "undefined") throw new Error("This browser cannot open zip files. Unzip it and choose the file inside.");
  return new Response(raw.stream().pipeThrough(new DecompressionStream("deflate-raw"))).text();
}

/* ---------- what a chosen file is ---------- */
const baseName = n => n.replace(/\.orca\.json$|\.json$|\.zip$|\.tf$/i, "").replace(/-offline$/i, "");
async function readProjectFile(file) {
  const n = file.name;
  let kind, text, from = n;
  if (/\.zip$/i.test(n)) {
    const skip = x => x.endsWith("/") || /(^|\/)(providers|\.terraform|node_modules|__MACOSX)\//.test(x) || /(^|\/)\._/.test(x);
    const ok = (await zipEntries(file)).filter(e => !skip(e.name) && e.uncomp <= MAX_TEXT);
    const depth = e => e.name.split("/").length;
    const best = re => ok.filter(e => re.test(e.name)).sort((a, b) => depth(a) - depth(b))[0];
    const d = best(/\.orca\.json$/i) || best(/(^|\/)graph\.json$/i);
    if (d) { kind = "orca"; text = await zipText(file, d); from = n + " › " + d.name; }
    else {
      const tfs = ok.filter(e => /\.tf$/i.test(e.name) && depth(e) <= 3).sort((a, b) => depth(a) - depth(b) || a.name.localeCompare(b.name));
      if (!tfs.length) throw new Error("There is no diagram (.orca.json) or Terraform (.tf) file in that zip.");
      kind = "tf"; text = (await Promise.all(tfs.map(e => zipText(file, e)))).join("\n\n"); from = `${n} › ${tfs.length} .tf file(s)`;
    }
  } else {
    if (file.size > MAX_TEXT) throw new Error("That file is too big to be a diagram (limit 6 MB).");
    text = await file.text();
    if (/\.tf$/i.test(n)) kind = "tf";
    else if (/\.json$/i.test(n)) kind = "orca";
    else throw new Error("Choose a .orca.json, .zip or .tf file.");
  }
  if (text.length > MAX_TEXT) throw new Error("That file is too big to import (limit 6 MB of text).");
  const info = { kind, text, from, name: baseName(n) };
  if (kind === "orca") {
    let g; try { g = JSON.parse(text); } catch { throw new Error("That file is not valid JSON."); }
    if (!g || !Array.isArray(g.nodes)) throw new Error("That JSON is not an Orcastrator diagram.");
    info.count = g.nodes.length; info.provider = g.settings?.provider || "aws";
    info.name = String(g.project?.name || info.name).slice(0, 80);
  }
  return info;
}

/* ---------- Import project ---------- */
function importDialog(prov, first) {
  prov = prov || S.hubProv || S.provider || "aws";
  const box = $("#box");
  let picked = null;
  const input = el("input", { type: "file", accept: ".json,.zip,.tf", style: "display:none" });
  const out = el("div");
  const drop = el("div", { class: "impdrop" },
    el("b", {}, "Drop a file here"), " or ", el("button", { onclick: () => input.click() }, "Choose file…"),
    el("small", {}, "A diagram file (.orca.json), a zip from Export > zip or the offline zip, or Terraform (.tf)."), input);
  ["dragenter", "dragover"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => { if (e.dataTransfer.files[0]) choose(e.dataTransfer.files[0]); });
  input.onchange = () => { if (input.files[0]) choose(input.files[0]); input.value = ""; };

  async function choose(file) {
    out.replaceChildren(el("p", { class: "muted" }, "Reading " + file.name + "…"));
    try { picked = await readProjectFile(file); } catch (e) { picked = null; return out.replaceChildren(el("div", { class: "issue error" }, e.message || String(e))); }
    const name = el("input", { value: picked.name || "imported", maxlength: 80 });
    const what = picked.kind === "orca"
      ? `Diagram with ${picked.count} resource(s), platform ${picked.provider}. Layout, settings and notes come back exactly as exported.`
      : "Terraform code. Orcastrator draws what it recognises and keeps the rest as code blocks.";
    const go = el("button", { class: "primary", onclick: async () => {
      go.disabled = true; go.textContent = "Importing…";
      try {
        try { await save(); } catch {}
        const r = await api("POST", "/projects/import", { kind: picked.kind, text: picked.text, name: name.value, provider: prov });
        closeDlg(); await refreshProjects(); await openProject(r.id);
        toast("Imported as “" + r.graph.project.name + "”." + (r.note ? " " + r.note + "." : ""), 8000);
      } catch (e) { go.disabled = false; go.textContent = "Import as new project"; fail(e); }
    } }, "Import as new project");
    name.addEventListener("keydown", e => { if (e.key === "Enter") go.click(); });
    out.replaceChildren(el("div", { class: "impsum" }, el("b", {}, picked.from), el("br"), el("span", { class: "muted" }, what)),
      el("div", { class: "f" }, el("label", {}, "Project name"), name), go);
    name.focus(); name.select();
  }

  box.replaceChildren(el("h3", { style: "margin-top:0" }, "Import project"),
    el("p", { class: "muted", style: "margin-top:0" }, "Makes a new project. Your other projects are not touched. To pull Terraform into the project you already have open, use its Code tab."),
    drop, out, el("div", { class: "row", style: "margin-top:10px" }, el("span", { style: "flex:1" }), el("button", { onclick: closeDlg }, "Cancel")));
  $("#dlg").style.display = "flex";
  if (first) choose(first);
}
window.importDialog = importDialog;

/* ---------- Offline export ---------- */
async function downloadExport(kind) {
  const r = await rawApi("GET", `/project/${S.pid}/export?kind=${kind}`);
  if (!r.ok) throw new Error(await msgOf(r));
  const cd = r.headers.get("Content-Disposition") || "", name = (/filename="([^"]+)"/.exec(cd) || [])[1] || "export";
  const url = URL.createObjectURL(await r.blob());
  const a = el("a", { href: url, download: name }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 4000);
}
window.downloadExport = downloadExport;

async function offlineDialog() {
  if (!S.pid) return;
  try { await save(); } catch { return; }
  const pid = S.pid, box = $("#box");
  let st, log = [], timer = null, busy = "", picked = null;
  try { st = await api("GET", `/project/${pid}/offline`); } catch (e) { return fail(e); }
  const open = () => $("#dlg").style.display !== "none" && S.pid === pid;
  const tf = !!S.env?.terraform;

  function draw() {
    picked = picked || new Set(st.meta?.platforms?.length ? st.meta.platforms : [st.this]);
    const running = !!timer;
    const plats = st.platforms.map(p => el("label", { class: "plat" },
      el("input", { type: "checkbox", checked: picked.has(p.id), disabled: running, onchange: e => { e.target.checked ? picked.add(p.id) : picked.delete(p.id); } }),
      p.label, p.id === st.this ? el("small", { class: "muted" }, " (this computer)") : ""));
    const get = el("button", { class: st.ready ? "" : "primary", disabled: running || !tf, onclick: prepare }, st.ready ? "Download providers again" : "Download providers");
    const zip = el("button", { class: "primary", disabled: running || !!busy, onclick: build }, busy || "Download zip");
    box.replaceChildren(el("h3", { style: "margin-top:0" }, "Export for use without internet"),
      el("p", { class: "muted", style: "margin-top:0" }, "Normally terraform init downloads the provider plugins from the internet. This zip includes them, so init works on a computer that is offline. Terraform itself is not included; the other computer needs it installed."),
      el("div", { class: "f" }, el("label", {}, "Providers in this project"), el("span", { class: "mono" }, st.providers.join(", ") || "none")),
      el("div", { class: "f" }, el("label", {}, "Computers the zip should work on"), ...plats,
        el("small", { class: "muted" }, "Each computer type adds about 100 MB or more per provider.")),
      !tf ? el("div", { class: "warnbox" }, "Terraform isn't installed on this computer. It is needed once, here, to download the providers.", reqLink("terraform")) : "",
      st.modules ? el("div", { class: "warnbox" }, "This project uses Terraform modules. Those are not included and are still downloaded by terraform init.") : "",
      st.ready ? el("div", { class: "impsum" }, el("b", {}, "Providers downloaded"), el("br"),
          el("span", { class: "muted" }, `${st.meta.at} · ${st.meta.platforms.join(", ")} · ${MB(st.size)}`))
        : (st.note ? el("div", { class: "warnbox" }, st.note) : ""),
      log.length ? el("div", { class: "offlog", id: "offlog" }, log.join("\n")) : "",
      el("div", { class: "row", style: "flex-wrap:wrap" }, get, st.ready ? zip : "", el("span", { style: "flex:1" }), el("button", { onclick: closeDlg }, "Close")));
    const lg = $("#offlog"); if (lg) lg.scrollTop = lg.scrollHeight;
  }

  async function prepare() {
    if (!picked.size) return toast("Choose at least one computer type.");
    try {
      const r = await api("POST", `/project/${pid}/offline`, { graph: S.g, platforms: [...picked] });
      log = []; attach(r.job);
    } catch (e) { fail(e); }
  }
  function attach(job) {
    let since = 0;
    const take = j => { for (const l of j.lines || []) log.push(l.x); since = j.total ?? since; };
    take(job);
    clearInterval(timer);
    timer = setInterval(async () => {
      if (!open()) { clearInterval(timer); timer = null; return; }
      try {
        const r = await api("GET", `/project/${pid}/job?since=${since}`), j = r.job;
        if (!j) return;
        take(j);
        if (j.status !== "running") {
          clearInterval(timer); timer = null;
          st = await api("GET", `/project/${pid}/offline`);
          if (j.status !== "ok") log.push("— failed. See the lines above.");
        }
        draw();
      } catch (e) { clearInterval(timer); timer = null; fail(e); draw(); }
    }, 1000);
    draw();
  }
  async function build() {
    busy = "Building the zip…"; draw();
    try { await downloadExport("offline"); toast("The zip is downloading. It includes README-OFFLINE.txt with the steps.", 8000); }
    catch (e) { fail(e); }
    busy = ""; if (open()) draw();
  }

  draw();
  $("#dlg").style.display = "flex";
  try {                                    // a download already running (dialog closed and reopened): follow it
    const r = await api("GET", `/project/${pid}/job?since=0`);
    if (r.job && r.job.status === "running" && r.job.action === "offline") { log = []; attach(r.job); }
  } catch {}
}
window.offlineDialog = offlineDialog;

/* ---------- wiring ---------- */
$("#impp").onclick = () => importDialog(S.provider);
addEventListener("dragover", e => { if ($("#hub").classList.contains("on") && e.dataTransfer?.types?.includes("Files")) e.preventDefault(); });
addEventListener("drop", e => {
  if (!$("#hub").classList.contains("on") || !e.dataTransfer?.files?.length || $("#dlg").style.display === "flex") return;
  e.preventDefault(); importDialog(S.hubProv, e.dataTransfer.files[0]);
});
})();
