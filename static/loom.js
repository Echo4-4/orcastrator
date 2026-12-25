/* Loom, built into Orcastrator.

   The page is the latest Loom (static/loom/index.html, copied from Loom by tools/update_loom_core.py), shown in a
   frame on Orcastrator's own address. The frame keeps Loom's styles and Orcastrator's apart, as the shadow root did
   before. The frame is on the same origin and reads Orcastrator's token from window.loomBridge, so the token is
   never put in an address. Inside it, static/loom/orca-pre.js sends Loom's API calls to /api/loom/* with Orcastrator's token, and
   static/loom/orca.js applies Orcastrator's theme, adds the Docker project finder and reports the tab and repo state
   back here through window.loomBridge.
   Uses Orcastrator's globals: show, goHome, theme, tsw, reqBanner, requirementsView, TOKEN. */

const LOOM_TABS = ["diff", "graph", "tree", "reflog", "compare", "sync", "pr", "branches", "rebase", "conflicts", "workspace",
                   "actions", "issues", "releases", "history", "stashes"];
let loomApp = null;

window.loomBridge = {
  token: () => TOKEN,
  mode: () => document.documentElement.dataset.theme === "light" ? "light" : "dark",
  visible: () => document.getElementById("loomv").classList.contains("on") && !document.hidden,
  pill(text, kind) { const p = document.getElementById("loompill"); p.textContent = text; p.className = "pill " + (kind || ""); },
  route(tab) { if (typeof window.orcaRoute === "function") window.orcaRoute("loom", tab); },
  toggleTheme() { theme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
                  document.querySelectorAll(".tsw").forEach(x => x._d && x._d()); },
  requirements(id) { if (typeof requirementsView === "function") requirementsView(id); },
};

async function loomView(want) {
  show("loomv");
  const $o = id => document.getElementById(id);
  $o("loomhome").onclick = goHome;
  if (typeof tsw === "function") $o("loomth").replaceChildren(tsw());
  if (!loomApp) loomApp = loomBuild();
  loomApp.open(want);
  $o("loomreq")?.remove();
  reqBanner(["git"], "Loom runs your own git, and it was not found on this computer.").then(b => { if (b) { b.id = "loomreq"; $o("loomhost").before(b); } });
}

function loomBuild() {
  const box = document.getElementById("loomhost");
  const frame = document.createElement("iframe");
  frame.title = "Loom: Git and GitHub";
  frame.id = "loomframe";
  let pending = null, ready = false;
  frame.addEventListener("load", () => {
    ready = true;
    const w = frame.contentWindow;
    if (pending && w.orcaLoom) w.orcaLoom.open(pending);
    else if (w.orcaLoom && w.orcaLoom.cur()) loomBridge.route(w.orcaLoom.cur());
    pending = null;
  });
  frame.src = "/static/loom/index.html";
  box.replaceChildren(frame);
  return {
    open(want) {
      const w = frame.contentWindow;
      if (!ready || !w.orcaLoom) { pending = want || pending; return; }
      if (want) w.orcaLoom.open(want);
      else loomBridge.route(w.orcaLoom.cur());
      w.orcaLoom.refresh();
      setTimeout(() => frame.focus(), 0);
    },
    cur: () => (ready && frame.contentWindow.orcaLoom ? frame.contentWindow.orcaLoom.cur() : "") || "",
  };
}
