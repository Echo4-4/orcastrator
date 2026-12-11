/* Page URLs for Orcastrator: /, /aws, /aws/<project>[/<tab>], /orca, /loom[/<tab>], /requirements[/<tool>], /help[/<section>].
   Sits on top of the existing view functions (goHome, hub, openProject, orcaView, loomView): it records the address
   when a view opens, and opens the right view for the address on load, Back/Forward and refresh.
   The server answers each of these paths with the same page (see PAGE in orca/server.py). */
(() => {
  const AWS_TABS = ["ov", "arch", "res", "sec"], TITLES = { aws: "AWS", azure: "Azure", gcp: "Google Cloud", orca: "Orca", loom: "Loom", servers: "Servers", requirements: "Requirements", help: "Help" };
  let quiet = 0;                                   // > 0 while an address is being applied: don't write history
  const here = () => location.pathname.replace(/\/+$/, "") || "/";
  const on = id => { const e = document.getElementById(id); return !!e && e.classList.contains("on"); };

  function go(path) {
    document.title = (TITLES[path.split("/")[1]] ? TITLES[path.split("/")[1]] + " · " : "") + "Orcastrator";
    if (quiet || here() === path) return;
    history.pushState(null, "", path);
  }
  const after = (name, fn) => {
    const f = window[name];
    window[name] = async function (...a) { const r = await f.apply(this, a); fn(...a); return r; };
  };
  const prov = () => (S.g && S.g.settings && S.g.settings.provider) || "aws";

  after("goHome", () => { if (on("home")) go("/"); });   // boot starts one goHome without waiting: ignore it if another page opened meanwhile
  after("hub", s => { if (s && s.name === "aws") go("/aws"); });
  after("openProject", () => go("/" + prov() + "/" + S.pid + "/" + (S.atab || "ov")));
  after("setTab", t => { if (on("app") && S.pid) go("/" + prov() + "/" + S.pid + "/" + t); });
  after("orcaView", () => go("/orca"));
  after("serversView", () => go(srvPath()));
  after("requirementsView", id => go("/requirements" + (typeof id === "string" && id ? "/" + id : "")));
  after("helpView", id => go("/help" + (typeof id === "string" && id ? "/" + id : "")));
  after("loomView", () => go("/loom/" + (typeof loomApp === "object" && loomApp ? loomApp.cur() : "")));
  window.orcaRoute = (sec, sub) => { if (sec === "loom" && on("loomv")) go("/loom/" + sub); };

  async function apply() {
    const [sec, a, b] = here().split("/").filter(Boolean);
    quiet++;
    try {
      if (!sec) await goHome();
      else if (sec === "orca") await orcaView();
      else if (sec === "servers") await serversView(a, b);
      else if (sec === "requirements") await requirementsView(a);
      else if (sec === "help") await helpView(a);
      else if (sec === "loom") await loomView(["diff", "graph", "tree", "reflog", "compare"].includes(a) ? a : undefined);
      else if (sec === "aws") {
        if (!a) await hub(S.schemas.aws);
        else if (!S.projects.some(p => p.id === a)) { toast("No project called " + a); history.replaceState(null, "", "/aws"); await hub(S.schemas.aws); }
        else { await openProject(a); if (AWS_TABS.includes(b)) setTab(b); }
      } else { history.replaceState(null, "", "/"); await goHome(); }   // azure, gcp (coming soon) or an unknown page: dashboard
    } catch (e) { fail(e); } finally { quiet--; }
    go(here());                                   // refresh the tab title
  }

  addEventListener("popstate", apply);
  const boot0 = window.boot;                      // deep link: let the app load, then open the page the address names
  window.boot = async function () {
    quiet++; try { await boot0(); } finally { quiet--; }
    if (here() !== "/") await apply();
  };
})();
