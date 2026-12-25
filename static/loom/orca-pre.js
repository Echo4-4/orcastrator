/* Loom inside Orcastrator, part 1 (runs before Loom's own script).
   Loom's page calls /api/<name> with an X-Loom-Token header. Inside Orcastrator the same API is at
   /api/loom/<name> behind Orcastrator's per-run token, so this rewrites those calls and nothing else. */
(() => {
  // The parent page (same origin) hands over Orcastrator's per-run token, so it never appears in an address
  let token = "";
  try { token = window.parent !== window && window.parent.loomBridge ? window.parent.loomBridge.token() : ""; } catch { token = ""; }
  sessionStorage.removeItem("loomToken");
  const real = window.fetch.bind(window);
  window.fetch = (url, opts = {}) => {
    if (typeof url === "string" && url.startsWith("/api/")) {
      const h = new Headers(opts.headers || {});
      h.delete("X-Loom-Token");
      h.set("X-Orca-Token", token);
      return real("/api/loom/" + url.slice(5), { ...opts, headers: h });
    }
    return real(url, opts);
  };
})();
