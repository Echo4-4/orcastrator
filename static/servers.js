/* Servers: the EC2 instances of your AWS projects, over SSH.
   /servers                      every instance, with its Terraform state
   /servers/<project>/<name>     one instance: test the connection, install Docker, add it to Orca, run commands
   All the work is done by the Orcastrator server with your own `ssh` (see orca/servers.py); the browser only shows it. */
const srvEsc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SRV = { pid: "", name: "", poll: null };

function srvPath() { return "/servers" + (SRV.pid ? "/" + SRV.pid + "/" + SRV.name : ""); }

async function serversView(pid, name) {
  show("serversv");
  SRV.pid = pid || ""; SRV.name = name || "";
  clearInterval(SRV.poll);
  const g = id => document.getElementById(id);
  g("serverhome").onclick = goHome;
  if (typeof tsw === "function") g("serversth").replaceChildren(tsw());
  const body = g("serversbody");
  try {
    if (pid && name) await srvDetail(body, pid, name); else await srvList(body);
    reqBanner(["ssh"], "Servers use your own ssh and ssh-keygen, and they were not found on this computer.").then(b => { if (b) body.prepend(b); });
  } catch (e) {
    body.innerHTML = `<div class="ac"><h4>Could not open this server</h4><div class="mut">${srvEsc(e.message || e)}</div>
      <p><button id="srvback">All servers</button></p></div>`;
    g("srvback").onclick = () => serversView();
  }
}

const srvChip = (s) => !s.applied ? `<span class="st wn">not applied</span>`
  : `<span class="st ${s.state === "running" ? "ok" : "wn"}">${srvEsc(s.state || "applied")}</span>`;

async function srvList(body) {
  const list = (await api("GET", "/servers")).servers;
  document.getElementById("serverspill").textContent = list.length + (list.length === 1 ? " server" : " servers");
  if (!list.length) {
    body.innerHTML = `<div class="sv-wrap"><div class="ac"><h4>No servers yet</h4>
      <p class="mut">Servers are the EC2 instances in your AWS projects. Add an EC2 instance on the Architecture tab, tick
      <b>Install Docker on first boot</b>, give it a public IP and a key pair, then Plan and Apply. It shows up here.</p>
      <button class="primary" id="srvaws">Open AWS</button></div></div>`;
    document.getElementById("srvaws").onclick = () => openAws().catch(fail);
    return;
  }
  body.innerHTML = `<div class="sv-wrap"><h1 class="sv-h">Servers</h1><div class="ac"><table class="t"><tr><th>Server</th><th>Project</th><th>Type</th><th>State</th><th>Address</th><th>Docker</th><th></th></tr>${
    list.map((s, i) => `<tr class="r" style="--i:${i}"><td><b>${srvEsc(s.name)}</b></td><td>${srvEsc(s.project)}</td><td>${srvEsc(s.instance_type)}</td>
      <td>${srvChip(s)}</td><td class="mono">${srvEsc(s.ip || "–")}</td><td>${s.wants_docker ? "installs on first boot" : "–"}</td>
      <td><button data-open="${srvEsc(s.pid)}/${srvEsc(s.name)}">Open</button></td></tr>`).join("")}</table></div></div>`;
  body.querySelectorAll("[data-open]").forEach(b => b.onclick = () => { const [p, n] = b.dataset.open.split("/"); serversView(p, n); });
}

function srvLine(out, l) {
  const d = document.createElement("div");
  d.className = "ln " + (l.s || "out"); d.textContent = l.x;
  out.append(d); out.scrollTop = out.scrollHeight;
}

/* poll one remote command until it ends; resolves with its final state */
function srvWatch(job, out) {
  return new Promise(resolve => {
    let since = 0, busy = false;
    const step = async () => {
      if (busy) return; busy = true;
      try {
        const v = (await api("GET", `/servers/job?id=${encodeURIComponent(job.id)}&since=${since}`)).job;
        v.lines.forEach(l => srvLine(out, l)); since = v.total;
        if (v.status !== "running") { clearInterval(SRV.poll); resolve(v); }
      } catch (e) { clearInterval(SRV.poll); srvLine(out, { s: "err", x: String(e.message || e) }); resolve({ status: "failed" }); }
      busy = false;
    };
    clearInterval(SRV.poll); SRV.poll = setInterval(step, 600); step();
  });
}

async function srvDetail(body, pid, name) {
  let s = (await api("GET", `/servers/${pid}/${name}`)).server;
  document.getElementById("serverspill").textContent = s.applied ? (s.state || "applied") : "not applied";
  const base = `/servers/${pid}/${name}`;
  const sshLine = () => `ssh ${s.key ? "-i " + s.key + " " : ""}${s.user}@${s.ip || "<address>"}`;
  body.innerHTML = `<div class="sv-wrap">
    <div class="sv-top"><button id="srvall">‹ Servers</button><h1 class="sv-h">${srvEsc(s.name)}</h1>${srvChip(s)}</div>
    <div class="mut sv-sub">Project <a href="/aws/${srvEsc(pid)}" id="srvproj">${srvEsc(s.project)}</a> · ${srvEsc(s.instance_type)}${s.instance_id ? " · " + srvEsc(s.instance_id) : ""}${s.ip ? " · <span class=mono>" + srvEsc(s.ip) + "</span>" : ""}</div>
    ${s.applied ? "" : `<div class="ac sv-note"><h4>Not running yet</h4><div class="mut">This instance has not been created. Open the project, then Plan and Apply. Once it has a public IP it can be used here.
      You can also type an address you already know under Connection.</div></div>`}
    <div class="sv-grid">
      <div class="ac"><h4>Connection</h4>
        <label>Login user<input id="sv-user" value="${srvEsc(s.user)}" spellcheck="false"></label>
        <div class="sv-keybox" id="sv-drop"><div class="sv-keyh">Key file <span class="mut">(the .pem you downloaded from AWS)</span></div>
          <div class="sv-row"><button class="primary" id="sv-pick" type="button">Choose key file…</button>
            <input type="file" id="sv-file" accept=".pem,.key,.cer,text/plain,application/x-pem-file" hidden>
            <span class="mut" id="sv-keystat">${s.key ? "Using " + srvEsc(s.key) : "or drop the file here"}</span>${s.key_uploaded ? '<button type="button" id="sv-forget">Remove saved copy</button>' : ""}</div>
          <details class="sv-path"${s.key && !s.key_uploaded && !s.key_made ? " open" : ""}><summary class="mut">Use a file by its path instead</summary>
            <input id="sv-key" value="${srvEsc(s.key)}" placeholder="/home/you/.ssh/${srvEsc(s.key_name || "my-key")}.pem" spellcheck="false"></details></div>
        ${s.key_made ? `<div class="sv-made">Orcastrator made this key pair when the server was created. The private key stays on this computer.
          <button id="sv-dlkey">Download .pem</button></div>` : ""}
        <label>Address override <span class="mut">(optional; otherwise the instance's public IP)</span><input id="sv-host" value="${srvEsc(s.host_override)}" placeholder="${srvEsc(s.ip || "203.0.113.10")}" spellcheck="false"></label>
        <div class="sv-row"><button id="sv-save">Save</button><button class="primary" id="sv-test">Test connection</button></div>
        <div id="sv-chk" class="sv-chk"></div>
        <p class="mut sv-fine">Amazon Linux logs in as <b>ec2-user</b>, Ubuntu as <b>ubuntu</b>. A key you choose with the button is copied to a private folder on this computer (owner-only, kept until you remove it); a key given by path is only handed to ssh and never copied.
          The security group must allow port 22 from your address.</p></div>
      <div class="ac"><h4>Docker</h4>
        <div id="sv-dstate" class="sv-d">Not checked yet. Press Test connection.</div>
        <p class="mut sv-fine">${s.wants_docker ? "This instance installs Docker by itself on first boot (it can take a minute or two after launch). You can also install it from here at any time." : "Install Docker here, or tick <b>Install Docker on first boot</b> on the EC2 node so new instances come with it."}</p>
        <div class="sv-row"><button class="primary" id="sv-install">Install Docker</button><button id="sv-orca">Add to Orca</button></div>
        <div id="sv-orcanote" class="mut sv-fine"></div>
        <div class="sv-out" id="sv-ilog" hidden></div></div>
    </div>
    <div class="ac sv-con"><h4>Console <span class="mut">each command runs over ssh on the server</span></h4>
      <div class="sv-out" id="sv-out"><div class="ln info">Try: docker ps, docker run --rm hello-world, docker run -d -p 80:80 nginx</div></div>
      <div class="sv-row"><input id="sv-cmd" class="mono" placeholder="docker ps" spellcheck="false" autocomplete="off"><button class="primary" id="sv-run">Run</button><button id="sv-stop" hidden>Stop</button></div>
      <div class="sv-chips">${["docker ps", "docker ps -a", "docker images", "docker run --rm hello-world", "docker run -d -p 80:80 nginx", "df -h", "uptime"]
        .map(c => `<button class="chip" data-c="${srvEsc(c)}">${srvEsc(c)}</button>`).join("")}</div>
      <div class="sv-row sv-ssh"><span class="mut">For a full interactive terminal use your own:</span><code class="mono" id="sv-sshline">${srvEsc(sshLine())}</code><button id="sv-copy">Copy</button></div>
    </div></div>`;
  const q = id => document.getElementById(id), out = q("sv-out");
  q("srvall").onclick = () => serversView();
  q("srvproj").onclick = e => { e.preventDefault(); openProject(pid).catch(fail); };
  body.querySelectorAll(".chip").forEach(b => b.onclick = () => { q("sv-cmd").value = b.dataset.c; q("sv-cmd").focus(); });
  q("sv-copy").onclick = async () => { try { await navigator.clipboard.writeText(sshLine()); toast("Copied"); } catch { toast(sshLine()); } };

  if (q("sv-dlkey")) q("sv-dlkey").onclick = async () => {
    try {
      const r = await rawApi("GET", base + "/key");
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(await r.blob()); a.download = `${pid}-${name}.pem`; document.body.append(a); a.click(); a.remove();
      toast("Saved to your downloads. Keep it private: chmod 600 on Mac/Linux.");
    } catch (e) { fail(e); }
  };
  const useKey = async file => {
    const st = q("sv-keystat");
    try {
      if (!file) return;
      if (file.size > 64 * 1024) throw new Error("That file is too big to be a key.");
      st.textContent = "Saving…";
      s = (await api("POST", base + "/key-upload", { filename: file.name, content: await file.text() })).server;
      q("sv-key").value = s.key; q("sv-sshline").textContent = sshLine();
      st.textContent = `Using ${file.name}, saved as ${s.key}`;
      toast("Key saved. Press Test connection.");
      if (!q("sv-forget")) { const b = document.createElement("button"); b.type = "button"; b.id = "sv-forget"; b.textContent = "Remove saved copy"; st.after(b); b.onclick = forget; }
    } catch (e) { st.textContent = s.key ? "Using " + s.key : "or drop the file here"; fail(e); }
    q("sv-file").value = "";
  };
  const forget = async () => {
    if (!confirm("Delete the copy of this key that Orcastrator saved? Your original file is not touched.")) return;
    try {
      s = (await api("POST", base + "/key-forget")).server;
      q("sv-key").value = s.key; q("sv-sshline").textContent = sshLine();
      q("sv-keystat").textContent = s.key ? "Using " + s.key : "or drop the file here"; q("sv-forget")?.remove();
    } catch (e) { fail(e); }
  };
  q("sv-pick").onclick = () => q("sv-file").click();
  q("sv-file").onchange = e => useKey(e.target.files[0]);
  if (q("sv-forget")) q("sv-forget").onclick = forget;
  const drop = q("sv-drop");
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); useKey(e.dataTransfer.files[0]); };
  const save = async () => {
    s = (await api("POST", base + "/settings", { user: q("sv-user").value, key: q("sv-key").value, host: q("sv-host").value })).server;
    q("sv-sshline").textContent = sshLine();
    return s;
  };
  q("sv-save").onclick = () => save().then(() => toast("Saved")).catch(fail);

  const lock = (busy) => { ["sv-test", "sv-install", "sv-orca", "sv-run"].forEach(i => q(i).disabled = busy); };
  const chips = c => !c.reachable ? `<span class="st bad">can't connect</span> <span class="mut">${srvEsc(c.error)}</span>`
    : `<span class="st ok">ssh works</span> <span class="st ${c.docker ? "ok" : "wn"}">${c.docker ? "docker installed" : "no docker"}</span>
       ${c.docker ? `<span class="st ${c.docker_group ? "ok" : "wn"}">${c.docker_group ? "can run docker" : "needs sudo for docker"}</span>` : ""}`;
  const test = async () => {
    lock(true); q("sv-chk").innerHTML = `<span class="mut">Connecting…</span>`;
    try {
      await save();
      const c = await api("POST", base + "/check");
      q("sv-chk").innerHTML = chips(c);
      q("sv-dstate").textContent = !c.reachable ? "Unknown: could not connect." : c.docker ? c.docker + (c.docker_group ? "" : "  (log out and in, or use sudo, to run it without sudo)") : "Docker is not installed yet.";
    } catch (e) { q("sv-chk").innerHTML = `<span class="st bad">error</span> <span class="mut">${srvEsc(e.message || e)}</span>`; }
    lock(false);
  };
  q("sv-test").onclick = test;

  q("sv-install").onclick = async () => {
    const log = q("sv-ilog"); log.hidden = false; log.replaceChildren(); lock(true);
    try {
      await save();
      const r = await api("POST", base + "/install-docker");
      const v = await srvWatch(r.job, log);
      toast(v.status === "ok" ? "Docker installed" : "Install failed. See the log.");
      if (v.status === "ok") await test();
    } catch (e) { srvLine(log, { s: "err", x: String(e.message || e) }); }
    lock(false);
  };

  q("sv-orca").onclick = async () => {
    lock(true); q("sv-orcanote").textContent = "Adding…";
    try {
      await save();
      const r = await api("POST", base + "/orca");
      q("sv-orcanote").innerHTML = `Added to Orca as <b>${srvEsc(r.host.name)}</b> (${srvEsc(r.url)}). <a href="/orca" id="sv-goorca">Open Orca →</a>
        <br>${srvEsc(r.warning)}${r.note ? `<pre class="sv-pre">${srvEsc(r.note)}</pre>` : ""}`;
      q("sv-goorca").onclick = e => { e.preventDefault(); orcaView(); };
    } catch (e) { q("sv-orcanote").textContent = e.message || String(e); }
    lock(false);
  };

  let cur = null;
  q("sv-stop").onclick = () => cur && api("POST", "/servers/job/stop", { id: cur.id }).catch(fail);
  const run = async () => {
    const cmd = q("sv-cmd").value.trim(); if (!cmd) return;
    lock(true); q("sv-stop").hidden = false;
    try {
      await save();
      const r = await api("POST", base + "/run", { cmd }); cur = r.job;
      await srvWatch(r.job, out);
      q("sv-cmd").value = "";
    } catch (e) { srvLine(out, { s: "err", x: String(e.message || e) }); }
    q("sv-stop").hidden = true; cur = null; lock(false); q("sv-cmd").focus();
  };
  q("sv-run").onclick = run;
  q("sv-cmd").onkeydown = e => { if (e.key === "Enter") run(); };
}
