/* Loom inside Orcastrator, part 2 (runs right after Loom's own script, so it can see Loom's functions).

   Loom's page is used unchanged; this file adapts it to Orcastrator:
   - colours follow Orcastrator's Light / Dark switch (Loom's own themes are not offered),
   - the tab and the repo state show in Orcastrator's address bar and top bar (/loom/<tab>, the status pill),
   - Orcastrator's Docker project finder sits above Branches,
   - the login button says that GitHub will show the name "Loom by Echo404",
   - the help page explains what is different here.
   The parent page (static/loom.js) provides window.loomBridge. */
(() => {
  let P = null;
  try { P = window.parent !== window && window.parent.loomBridge ? window.parent : null; } catch { P = null; }
  const bridge = P ? P.loomBridge : { mode: () => "dark", visible: () => true, pill() {}, route() {}, toggleTheme() {}, requirements() {} };

  /* ---- 1. colours: one theme, built from Orcastrator's palette, in its light and dark modes ---- */
  const ORCA_DARK = { canvas: "#07080e", surface: "#10121ccc", elevated: "#151827", inset: "#04050a99", border: "#ffffff1c",
    text: "#f1f2f8", text2: "#c3c7d8", muted: "#9298b0", accent: "#8b6cff", onAccent: "#ffffff", success: "#4cc26b",
    warning: "#e3b341", danger: "#ff7b72", info: "#22b8c7", lanes: ["#8b6cff", "#22b8c7", "#e3b341", "#4cc26b", "#ff7b72", "#5cc8e0"],
    ui: '"IBM Plex Sans","Segoe UI",system-ui,-apple-system,sans-serif', mono: 'ui-monospace,"JetBrains Mono","SF Mono",Menlo,Consolas,monospace',
    rs: "8px", rm: "12px", pattern: PAT.grid("#ffffff", .035, .04), patternSize: PAT.gridSize, x: { "--vignette": "inset 0 0 160px #000a" } };
  const ORCA_LIGHT = { canvas: "#eceef8", surface: "#ffffff", elevated: "#ffffff", inset: "#f6f7fc", border: "#cfd4e6",
    text: "#16182b", text2: "#33374f", muted: "#5d637d", accent: "#6a48f0", onAccent: "#ffffff", success: "#17692b",
    warning: "#8a5a00", danger: "#b4231f", info: "#0e7490", lanes: ["#6a48f0", "#0e7490", "#8a5a00", "#17692b", "#b4231f", "#1f6f80"],
    ui: ORCA_DARK.ui, mono: ORCA_DARK.mono, rs: "8px", rm: "12px", pattern: PAT.grid("#1e286e", .035, .04), patternSize: PAT.gridSize };
  for (const k of Object.keys(THEMES)) delete THEMES[k];
  THEMES.orca = { name: "Orcastrator", desc: "Follows Orcastrator's Light / Dark switch", modes: { dark: mk(1, ORCA_DARK), light: mk(0, ORCA_LIGHT) } };
  let repoState = "";
  const loomApplyAppearance = applyAppearance;
  applyAppearance = function () {
    const light = bridge.mode() === "light", pal = light ? ORCA_LIGHT : ORCA_DARK;
    // as before in Orcastrator, the accent follows the repo: teal when clean, amber with changes, red in a conflict
    const accent = { clean: pal.info, dirty: pal.warning, conflict: pal.danger }[repoState] || "";
    Object.assign(S.appearance, { theme: "orca", mode: light ? "light" : "dark", accent });
    return loomApplyAppearance();
  };
  $("#mode").onclick = () => bridge.toggleTheme();          // Loom's Alt+M and "Toggle light / dark" switch Orcastrator's theme
  if (P) new MutationObserver(() => applyAll()).observe(P.document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  // Settings > Appearance: drop the theme gallery, mode and accent (Orcastrator and the repo state set those), keep density, size, pattern, tint
  const loomSecHTML = secHTML;
  secHTML = function (k) {
    const html = loomSecHTML(k);
    if (k !== "appearance") return html;
    const t = document.createElement("template"); t.innerHTML = html;
    t.content.querySelectorAll('.tgrid,[data-label^="theme "],[data-label^="mode "],[data-label^="accent colour"],.srow.sub').forEach(x => x.remove());
    t.content.querySelectorAll(".hint").forEach(x => { if (/pairs well with code rain/.test(x.textContent)) x.remove(); });
    const note = row("Colours", "Loom uses Orcastrator's colours. Switch Light / Dark in the top bar (or Alt+M)", "");
    return note + t.innerHTML;
  };

  /* ---- 2. address bar and status pill ---- */
  const loomSetTab = setTab;
  setTab = function (t, ...rest) { const r = loomSetTab.call(this, t, ...rest); bridge.route(t); return r; };
  function pill() {
    const files = (st && st.files) || [], n = files.length;
    const conf = files.some(f => f.x == "U" || f.y == "U" || f.x + f.y == "AA" || f.x + f.y == "DD");
    let text = "no repo", kind = "";
    if (rmap) text = "GitHub · " + rmap.repo;
    else if (st && st.branch) { text = st.branch + " · " + (conf ? "conflict" : n ? n + " changed" : "clean"); kind = conf ? "err" : n ? "warn" : "ok"; }
    else if (path) text = "not a repo";
    bridge.pill(text, kind);
    const state = rmap || !(st && st.branch) ? "" : conf ? "conflict" : n ? "dirty" : "clean";
    if (state !== repoState) { repoState = state; applyAll(); }
  }
  // Loom polls every 8 s; while another Orcastrator page is showing, the frame is hidden and polling waits
  const loomRefresh = refresh;
  refresh = function (...a) {
    if (!bridge.visible()) return Promise.resolve();
    const p = loomRefresh.apply(this, a); Promise.resolve(p).then(pill, pill); return p;
  };
  const loomRailStatus = railStatus;
  railStatus = function (...a) { return bridge.visible() ? loomRailStatus.apply(this, a) : Promise.resolve(); };
  window.orcaLoom = { cur: () => tab, open: t => { if (t && t !== tab) setTab(t); }, refresh: () => refresh(), pill };

  /* ---- 3. Docker projects (Orcastrator's finder: compose stacks Docker knows, plus a short scan of your home folder) ---- */
  const left = document.querySelector("main > aside.panel");
  left.insertAdjacentHTML("afterbegin", '<h3 class="dkh"><i class="dot" style="--c:var(--info)"></i>Docker projects'
    + '<button class="btn ghost mini" id="dkr" title="Scan again" aria-label="Scan for Docker projects again">↻</button></h3>'
    + '<div id="dklist"><div class="dim">Looking for Dockerfiles and compose files…</div></div>');
  let dkAt = 0, dkBusy = false, dkList = [];
  async function dockerScan(force) {
    if (dkBusy || (!force && Date.now() - dkAt < 60000)) return;
    dkBusy = true;
    const box = $("#dklist");
    if (force || !box.querySelector("[data-dk]")) box.innerHTML = '<div class="dim">Scanning…</div>';
    try {
      const r = await fetch("/api/docker_projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || j.error || "scan failed");
      dkAt = Date.now(); dkList = j.projects || [];
      box.innerHTML = dkList.map((p, i) => '<div class="it dk' + (p.path === path ? " on" : "") + '" data-dk="' + i + '" role="button" tabindex="0" title="' + esc(p.path + "\n" + p.files.join(", ")) + '">'
        + '<span class="fn">' + esc(p.name) + '</span><span class="dkt">' + p.kinds.map(k => k === "Compose" ? "compose" : "docker").join(" · ") + "</span>"
        + (p.total ? '<span class="dkt ' + (p.running ? "up" : "") + '">' + p.running + "/" + p.total + " up</span>" : "")
        + (p.repo ? '<span class="dkt">⎇ ' + esc(p.branch || "—") + (p.changed ? " ~" + p.changed : "") + "</span>"
                  : '<button class="mini" data-dki="' + i + '" title="Run git init here, then open it">track</button>') + "</div>").join("")
        || '<div class="dim">No Docker projects found' + (j.docker ? "" : " (Docker is not running or not installed)") + "."
          + (j.docker ? "" : '<button class="mini dkreq" data-req="docker-access">Open Requirements ›</button>') + "</div>";
    } catch (e) { box.innerHTML = '<div class="dim">' + esc(e.message || e) + "</div>"; }
    dkBusy = false;
  }
  async function openDocker(e) {
    const req = e.target.closest("[data-req]");
    if (req) return bridge.requirements(req.dataset.req);
    const ini = e.target.closest("[data-dki]"), row = e.target.closest("[data-dk]");
    const p = dkList[+(ini ? ini.dataset.dki : row && row.dataset.dk)];
    if (!p) return;
    if (ini) {
      const r = await fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: p.path, action: "init" }) });
      if (!r.ok) { toast((await r.json()).detail || "git init failed", "bad"); return; }
    }
    switchRepo(p.path, "tree");
    dkAt = 0; dockerScan(true);
  }
  $("#dklist").addEventListener("click", openDocker);
  $("#dklist").addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-dk]")) { e.preventDefault(); openDocker(e); } });
  $("#dkr").onclick = () => dockerScan(true);
  window.addEventListener("focus", () => dockerScan(false));

  /* ---- 4. Login with GitHub: say which name GitHub shows ---- */
  const NOTE = 'GitHub will show the name “Loom by Echo404”';
  const NOTE_LONG = "Orcastrator signs in through Loom's GitHub App, so GitHub's pages will show the name “Loom by Echo404”. "
    + "This login is Orcastrator's own (kept in the system keychain as “orcastrator-github”), separate from the standalone Loom's.";
  const acw = document.querySelector(".acw");
  acw.insertAdjacentHTML("beforeend", '<small class="ghnote" id="ghnote">' + NOTE + "</small>");
  $("#ghb").setAttribute("aria-describedby", "ghnote");
  const loomAcctRender = acctRender;
  acctRender = function () { const r = loomAcctRender(); acw.classList.toggle("in", !!acct.connected); return r; };
  acctRender();
  new MutationObserver(() => {                               // the code dialog: add the note under "Copy code and open GitHub"
    const go = document.querySelector(".dlg #dgo");
    if (go && !document.querySelector(".dlg .ghnote")) go.parentElement.insertAdjacentHTML("afterend", '<p class="ghnote">' + NOTE_LONG + "</p>");
  }).observe(document.body, { childList: true, subtree: true });

  /* ---- 5. help: what is different inside Orcastrator ---- */
  const help = $("#help .hb");
  if (help) {
    const term = [...help.querySelectorAll("h4")].find(h => h.textContent.trim() === "Terminal");
    if (term) { if (term.nextElementSibling && term.nextElementSibling.tagName === "PRE") term.nextElementSibling.remove(); term.remove(); }
    help.insertAdjacentHTML("beforeend", '<div class="orcahelp"><h4>Inside Orcastrator</h4>'
      + "<p>This is the full Loom, built into Orcastrator. It needs no second server and nothing to install: it uses Orcastrator's address and per-run token, "
      + "and Orcastrator's Light / Dark switch sets its colours. Every tab has its own address (<code>/loom/graph</code>, <code>/loom/actions</code>…).</p>"
      + "<p><b>Login with GitHub</b> here is separate from the standalone Loom's: it is kept in your system keychain as <code>orcastrator-github</code> "
      + "(or in memory only if there is no keychain). GitHub shows the app's name, <b>Loom by Echo404</b>, because Orcastrator uses Loom's GitHub App. "
      + "Set <code>ORCA_GITHUB_CLIENT_ID</code> and <code>ORCA_GITHUB_APP_SLUG</code> to use your own app.</p>"
      + "<p><b>Docker projects</b> (left column) lists folders with a Dockerfile or compose file: stacks Docker already knows, and a short scan of your home folder. "
      + "Click one to open it; <b>track</b> runs <code>git init</code> in a folder that isn't a repo yet.</p>"
      + "<p>Loom's settings are saved in Orcastrator's data folder (<code>loom-settings.json</code>).</p></div>");
    help.querySelectorAll("p").forEach(p => { p.innerHTML = p.innerHTML.replace("The ☀ button switches light and dark.", "<code>Alt+M</code> switches Orcastrator between light and dark."); });
  }

  applyAll();
  pill();
  dockerScan(true);
})();
