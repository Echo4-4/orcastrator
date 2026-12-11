/* Loom, built into Orcastrator.

   Same screens as the standalone Loom (branches and files, Diff / Graph / Tree / Reflog / Compare, command feed,
   file viewer, GitHub mapping, folder picker, command palette), running on Orcastrator's own server (/api/loom/*)
   and styled by Orcastrator's theme. The UI lives in a shadow root so Loom's class names cannot clash with
   Orcastrator's; colours come from the --lm-* tokens in loom.css, so the Light / Dark switch restyles it.
   Uses Orcastrator's globals: api, show, goHome, fail, theme, tsw. */

const LOOM_HTML = `<div class="wrap" id="wrap"><div class="bgfx"></div><div class="vig"></div>
<header>
<div class="hr"><span class="tag"><b>Git &amp; GitHub, made easy.</b><br>Stage, commit, branch and push from one screen, and map any repo as a tree.</span>
<form id="open"><input id="path" placeholder="/path/to/repo  or  https://github.com/owner/repo"><button type="button" class="btn pick" data-for="path" title="Browse folders">📁 Browse</button><button class="btn pri">Open</button></form>
<button class="btn" id="helpb" style="--k:#6366f1">? Help</button></div>
</header>
<main>
<aside class="panel">
<h3 class="dkh"><i class="dot" style="--c:#22b8c7"></i>Docker projects<button class="btn ghost mini" id="dkr" title="Scan again">↻</button></h3><div id="dklist"><div class="dim">Looking for Dockerfiles and compose files…</div></div>
<h3><i class="dot"></i>Branches</h3><div id="branches"></div>
<form class="row" id="nbf"><input id="nb" placeholder="new-branch"><button class="btn">+</button></form>
<h3><i class="dot" style="--c:var(--ac2)"></i>Files</h3><div id="files"></div>
</aside>
<section class="panel">
<div class="tabs"><button data-t="diff" class="on">Diff</button><button data-t="graph">Graph</button><button data-t="tree">Tree</button><button data-t="reflog">Reflog</button><button data-t="compare">Compare</button><button class="btn ghost" id="cpt" style="margin-left:auto">Copy tree</button></div>
<pre id="view">Paste a folder path above to open a local repo, or a GitHub link
(or drag one onto this page) to see it as a tree.

Press ? for help.</pre>
</section>
<aside class="panel">
<h3><i class="dot" style="--c:#bd93f9"></i>Agent</h3>
<textarea id="msg" rows="3" placeholder="Commit message"></textarea>
<div class="btns">
<button class="btn" data-a="init">Init</button><button class="btn" data-a="add_all">Add all</button>
<button class="btn pri" data-a="commit">Commit</button><button class="btn" data-a="fetch">Fetch</button>
<button class="btn" data-a="pull">Pull</button><button class="btn pri" data-a="push">Push</button>
<button class="btn" data-a="stash">Stash</button><button class="btn" data-a="stash_pop">Pop</button>
</div>
<h3><i class="dot" style="--c:var(--ac2)"></i>Remote · HTTPS</h3>
<form class="row" id="rmf"><input id="rurl" placeholder="https://github.com/you/repo.git"><button class="btn" style="--k:#0d9488">Set</button></form>
<div class="row"><input id="tok" type="password" placeholder="GitHub token (never saved)" autocomplete="off"><button class="btn pri" id="pt" style="--k:#ea580c">Push</button></div>
<h3 class="fh"><span><i class="dot" style="--c:#f5c542"></i>Command feed</span><button class="btn ghost" id="fclr" title="Remove all unpinned cards">Clear</button></h3>
<div id="feed"></div>
<form id="cmdf"><input id="cmd" placeholder="git log --oneline -10"></form>
</aside>
</main>
<footer id="bar"></footer>
<div id="bowd"></div><div id="shuttle"></div></div>
<div id="fv" hidden><div class="fvb"><div class="fvh"><b id="fvn"></b><small id="fvm"></small><span class="sp"></span><button class="btn ghost" id="fvc">Copy</button><button class="btn ghost" id="fvx">Close ✕</button></div><div id="fvbody"></div></div></div>
<div id="cm" hidden><div class="fvb"><div class="fvh"><b id="cmn"></b><small id="cmm"></small><span class="sp"></span><button class="btn ghost" data-v="a">Keep all repo</button><button class="btn ghost" data-v="b">Take all other</button><button class="btn ghost" data-v="ab">Join all</button><button class="btn pri" id="cms" disabled>Save merge</button><button class="btn ghost" id="cmx">Close ✕</button></div><div id="cmbody"></div></div></div>
<div id="help" hidden><div class="hb">
<div class="row"><h2>Loom help</h2><button class="btn ghost" id="hx">Close ✕</button></div>
<p>Loom is a private dashboard for Git and GitHub, built into Orcastrator. It only works on this machine (127.0.0.1) and shows every git command it runs.</p>
<h4>Quick start</h4>
<ol><li>Paste your repo folder in the top box and click <b>Open</b>.</li><li>Click <code>+</code> beside a file (or <b>Add all</b>) to stage it.</li><li>Write a message and click <b>Commit</b>.</li><li>Click <b>Push</b>.</li></ol>
<h4>See a repo as a tree</h4>
<p>Opening a local folder shows its files in the <b>Tree</b> tab. To map a GitHub repo, paste its link in the top box or drag the link onto the page. For private repos or rate-limit errors, put a token in the token box first. <b>Copy tree</b> copies a text version.</p>
<h4>Push over HTTPS</h4>
<ol><li>On GitHub: Settings → Developer settings → Personal access tokens. Create a fine-grained token with <i>Contents: Read and write</i> for your repo.</li><li>Paste <code>https://github.com/you/repo.git</code> in the Remote box and click <b>Set</b>.</li><li>Paste the token in the token box and click the orange <b>Push</b>. The first push sets the upstream branch for you.</li></ol>
<p>The token stays in this page's memory and is passed to git for that one push. It is not saved in <code>.git/config</code> (needs git 2.31+). To avoid pasting it, run <code>git config --global credential.helper store</code> in a terminal, push once there, then use the normal <b>Push</b> button.</p>
<h4>Buttons</h4>
<p><b>Fetch</b> checks the remote. <b>Pull</b> brings changes in. <b>Stash</b> shelves your edits and <b>Pop</b> brings them back. <b>Init</b> makes a new repo. Click a branch to switch, or type a name and <code>+</code> to create one. The bottom box runs any git command.</p>
<h4>Compare folders</h4>
<p>Open the <b>Compare</b> tab, paste another folder (or a single file) and click Compare. Loom lists files that are different, only in the other folder, or only in this repo. <b>Review &amp; merge</b> lets you pick repo, other or both for every changed block. <b>Take other</b> replaces (or copies in) the other version. <b>Join both</b> keeps both sides' lines. <b>Delete</b> removes a repo-only file. Tick several files to act on them at once. The other side is never changed, and every overwritten file is backed up to <code>~/.loom-backups</code> first.</p>
<h4>Inside Orcastrator</h4>
<p>Loom has no separate server to start. It uses Orcastrator's own local address and the same per-run token, and the Light / Dark switch at the top of the page restyles it along with everything else.</p>
<p>Shortcuts: <code>Ctrl/Cmd+K</code> opens the command palette, which lists each action's key. <code>Esc</code> twice resets the view. <code>?</code> opens this page, <code>Esc</code> closes it. <code>Alt+M</code> switches light and dark.</p>
</div></div>
<div id="fb" hidden><div class="fbb"><div class="fbh"><button type="button" class="btn ghost" id="fbu" title="Up one level">↑ Up</button><button type="button" class="btn ghost" id="fbhome" title="Home folder">⌂</button><input id="fbp" spellcheck="false" autocomplete="off" title="Type a path and press Enter"></div><div id="fbl"></div><div class="fbf"><label><input type="checkbox" id="fbhid">hidden</label><span class="fn" id="fbs"></span><span class="sp" style="flex:1"></span><button type="button" class="btn ghost" id="fbx">Cancel</button><button type="button" class="btn pri" id="fbok">Select</button></div></div></div>
<div id="pal" hidden><div class="pb"><input id="pq" placeholder="Type a command…" autocomplete="off"><div id="pl"></div></div></div>
<div id="whisper"></div>`;

let loomApp = null;
async function loomView(want) {
  show("loomv");
  const $o = id => document.getElementById(id);
  $o("loomhome").onclick = goHome;
  if (typeof tsw === "function") $o("loomth").replaceChildren(tsw());
  try { if (!loomApp) loomApp = await loomBuild(); } catch (e) { fail(e); return; }
  loomApp.open(want);
  document.getElementById("loomreq")?.remove();
  reqBanner(["git"], "Loom runs your own git, and it was not found on this computer.").then(b => { if (b) { b.id = "loomreq"; document.getElementById("loomhost").before(b); } });
}

async function loomBuild() {
  const css = await (await fetch("/static/loom-ui.css")).text();
  const HOST = document.getElementById("loomv"), box = document.getElementById("loomhost");
  const SR = box.attachShadow({ mode: "open" });
  const style = document.createElement("style"); style.textContent = css;
  SR.append(style); { const t = document.createElement("template"); t.innerHTML = LOOM_HTML; SR.append(t.content); }
  const W = SR.getElementById("wrap");
  const on = () => HOST.classList.contains("on");

  // ---- plumbing between Loom's screens and Orcastrator
  const LS = { get: k => { try { return localStorage.getItem("loom" + k) || ""; } catch { return ""; } },
               set: (k, v) => { try { localStorage.setItem("loom" + k, v); } catch { /* storage blocked */ } } };
  const copy = async t => { try { await navigator.clipboard.writeText(t); } catch {
    const a = document.createElement("textarea"); a.value = t; document.body.append(a); a.select();
    try { document.execCommand("copy"); } catch { /* nothing else to try */ } a.remove(); } };
  const flip = () => { theme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
                       document.querySelectorAll(".tsw").forEach(x => x._d && x._d()); };
  const post = (name, body) => api("POST", "/loom/" + name, body);           // throws Error(message)
  async function git(action, args = {}) {                                     // never throws: the feed shows the failure
    try { return await api("POST", "/loom/run", { path, action, args }); }
    catch (e) { return { command: action, stdout: "", stderr: String(e.message || e), exit_code: 1, duration: 0 }; }
  }
  function pill() {                                                           // the status chip in Orcastrator's top bar
    const p = document.getElementById("loompill"), n = (st.files || []).length;
    const conf = (st.files || []).some(f => f.x == "U" || f.y == "U" || f.x + f.y == "AA" || f.x + f.y == "DD");
    let t = "no repo", k = "";
    if (rmap) t = "GitHub · " + rmap.repo;
    else if (st.branch) { t = st.branch + " · " + (conf ? "conflict" : n ? n + " changed" : "clean"); k = conf ? "err" : n ? "warn" : "ok"; }
    else if (path) t = "not a repo";
    p.textContent = t; p.className = "pill " + k;
  }

  // ---- Loom (unchanged logic from here, except where it talks to the server or the page)
  const $=s=>SR.querySelector(s);
  let path=LS.get("Path"),st={},tab="diff",rmap=null,curTree=null;
  const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  $("#path").value=path;

  async function act(action,args={}){
    if(!path){view("Open a repo first.");return}
    const d=document.createElement("div");d.className="card run";d.innerHTML='<div class="ch"><code>running…</code></div>';
    $("#feed").prepend(d);keepPins();
    const r=await git(action,args);
    d.className="card "+(r.exit_code?"bad":"ok");
    d.innerHTML='<div class="ch"><i class="gl">'+(GL[(r.command.split(" ")[1]||"")]||"⌘")+'</i><b>'+(r.exit_code?"✗":"✓")+'</b><code></code><small>'+r.duration+'s</small></div><pre></pre><div class="ca"><button class="btn ghost">Copy</button><button class="btn ghost">Re-run</button><button class="btn ghost">Pin</button><button class="btn ghost">Delete</button></div>';
    d.querySelector("code").textContent="$ "+r.command;
    typeInto(d.querySelector("pre"),(r.stdout+r.stderr).trim()||"(no output)");
    const [cp,rr,pn,dl]=d.querySelectorAll(".ca button");dl.onclick=()=>d.remove();pn.onclick=()=>{d.classList.toggle("pin");pn.textContent=d.classList.contains("pin")?"Unpin":"Pin";keepPins()};
    cp.onclick=()=>copy(r.command);
    rr.onclick=()=>{d.classList.add("old");act(action,args)};
    ambient(action,args,r);await refresh();
  }
  function view(t){$("#view").innerHTML=esc(t).split("\n").map(l=>'<span class="'+(l[0]=="+"?"a":l[0]=="-"?"d":l.startsWith("@@")?"h":"")+'">'+l+"</span>").join("\n")}

  function parse(t){
    const L=t.split("\n").filter(Boolean),h=L.shift()||"";
    const m=h.match(/^## (?:No commits yet on |Initial commit on )?(\S+?)(?:\.\.\.(\S+))?(?: \[(.+)\])?$/);
    const n=(re)=>+((m&&m[3]||"").match(re)||[0,0])[1];
    st={branch:m?m[1]:h.slice(3),up:m&&m[2],ahead:n(/ahead (\d+)/),behind:n(/behind (\d+)/),
        files:L.map(l=>({x:l[0],y:l[1],name:l.slice(3)}))};
  }
  async function refresh(){
    if(!path)return;
    const s=await git("status");
    if(s.exit_code){st={};render();if(!rmap)view((s.stderr.trim()||"Not a git repo")+"\n\nTip: hit Init to create one here.");return}
    parse(s.stdout);
    const [b,l,o]=await Promise.all([git("branches"),git("log"),git("origin")]);
    if(!o.exit_code&&SR.activeElement!=$("#rurl"))$("#rurl").value=o.stdout.trim();
    st.branches=b.stdout.split("\n").filter(Boolean).map(x=>({cur:x[0]=="*",name:x.slice(2)}));
    st.log=l.stdout;render();
    if(tab=="graph"&&!rmap&&st.log!==lastLog)showGraph();lastLog=st.log;
  }
  function render(){
    $("#branches").innerHTML=(st.branches||[]).map(b=>'<div class="it'+(b.cur?" on":"")+'" data-b="'+esc(b.name)+'">'+(b.cur?"●":"○")+" "+esc(b.name)+"</div>").join("")||'<div class="dim">—</div>';
    $("#files").innerHTML=(st.files||[]).map((f,i)=>{
      const staged=f.x!=" "&&f.x!="?",b=f.x=="?"?"U":(staged?f.x:f.y);
      return '<div draggable="true" class="it'+fx(f)+'" data-i="'+i+'"><span class="bd b'+b+'">'+b+'</span><span class="fn">'+esc(f.name)+'</span><button class="mini" data-s="'+i+'">'+(staged?"−":"+")+"</button></div>"}).join("")||'<div class="dim">working tree clean</div>';
    const c=(st.files||[]).length;
    $("#bar").innerHTML=path?'<span>'+esc(path)+'</span><span class="b">⎇ '+esc(st.branch||"—")+'</span><span id="ah" title="Ahead of / behind upstream">↑'+(st.ahead||0)+' ↓'+(st.behind||0)+'</span><span class="s">~'+c+' changed</span><span class="sp"></span><span id="clk"></span>':"";
    tick();fx2(c);
  }
  const tick=()=>{const e=$("#clk");if(e)e.textContent=new Date().toLocaleTimeString()};

  $("#branches").onclick=e=>{const b=e.target.closest("[data-b]");if(b)act("switch",{branch:b.dataset.b})};
  $("#files").onclick=async e=>{
    const s=e.target.closest("[data-s]"),it=e.target.closest("[data-i]");if(!it)return;
    const f=st.files[+it.dataset.i],staged=f.x!=" "&&f.x!="?";
    if(s){act(staged?"unstage":"add",{file:f.name});return}
    tab="diff";SR.querySelectorAll(".tabs button").forEach(x=>x.classList.toggle("on",x.dataset.t=="diff"));
    if(f.x=="?"){view("Untracked file. Stage it (+) to include it in the next commit.");return}
    const r=await git("diff",{file:f.name,staged});view(r.stdout||r.stderr||"(no diff)");
  };
  function setTab(t){tab=t;window.orcaRoute&&window.orcaRoute("loom",t);SR.querySelectorAll(".tabs button[data-t]").forEach(x=>x.classList.toggle("on",x.dataset.t==t));
    if(t=="graph")showGraph();else if(t=="reflog")showReflog();else if(t=="tree")showTree();else if(t=="compare")showCompare();else view("Pick a file on the left to see its diff.")}
  SR.querySelectorAll(".tabs button[data-t]").forEach(b=>b.onclick=()=>setTab(b.dataset.t));
  const srt=([a,x],[b,y])=>(!!x.f-!!y.f)||a.localeCompare(b);
  const fmt=b=>b>1e6?(b/1e6).toFixed(1)+" MB":b>1e3?(b/1e3).toFixed(1)+" KB":b?b+" B":"";
  function buildTree(files){const root={d:{},n:0,s:0};
    for(const f of files){let n=root;const p=f.p.split("/");n.n++;n.s+=f.s||0;
      p.forEach((seg,i)=>{if(i==p.length-1)n.d[seg]={f:1,s:f.s||0,p:f.p,h:f.h||""};else{n=n.d[seg]=n.d[seg]||{d:{},n:0,s:0};n.n++;n.s+=f.s||0}})}
    return root}
  function nodeHtml(d,open){return Object.entries(d).sort(srt).map(([k,v])=>v.f?'<div class="tf" data-p="'+esc(v.p)+'" data-h="'+esc(v.h)+'" data-s="'+(v.s||0)+'">📄 '+esc(k)+'<small>'+fmt(v.s)+'</small></div>':'<details'+(open?' open':'')+'><summary>📁 '+esc(k)+'<small>'+v.n+' files'+(v.s?' · '+fmt(v.s):'')+'</small></summary>'+nodeHtml(v.d,false)+'</details>').join("")}
  function asText(d,pre=""){const e=Object.entries(d).sort(srt);return e.map(([k,v],i)=>{const last=i==e.length-1;return pre+(last?"└── ":"├── ")+k+(v.f?"":"/")+"\n"+(v.f?"":asText(v.d,pre+(last?"    ":"│   ")))}).join("")}
  async function showTree(){
    let files,title;
    if(rmap){files=rmap.files;title="github.com/"+rmap.repo+" @ "+rmap.branch+(rmap.truncated?" (truncated by GitHub)":"")+(rmap.description?" — "+rmap.description:"")}
    else{if(!path){view("Open a repo first.");return}
      const r=await git("ls");if(r.exit_code){view("Not a git repo yet. Hit Init, or paste a GitHub link above to map it.");return}
      files=r.stdout.split("\0").filter(Boolean).map(p=>({p,s:0}));title=path}
    curTree=buildTree(files);
    $("#view").innerHTML='<div class="tr"><div class="dim">'+esc(title)+' · '+files.length+' files</div>'+nodeHtml(curTree.d,true)+"</div>"}
  async function loadRemote(u){
    view("Mapping "+u+" …");
    let j;try{j=await post("remote",{url:u,token:$("#tok").value})}catch(e){rmap=null;pill();view("✗ "+e.message);return}
    rmap=j;pill();setTab("tree")}
  $("#cpt").onclick=()=>{if(curTree)copy(asText(curTree.d))};
  addEventListener("dragover",e=>{if(on())e.preventDefault()});
  addEventListener("drop",e=>{if(!on())return;e.preventDefault();const t=(e.dataTransfer.getData("text/uri-list")||e.dataTransfer.getData("text/plain")||"").trim().split("\n")[0];if(/github\.com/.test(t)){$("#path").value=t;loadRemote(t)}});
  const hp=v=>$("#help").hidden=!v;$("#helpb").onclick=()=>hp(true);$("#hx").onclick=()=>hp(false);$("#help").onclick=e=>{if(e.target.id=="help")hp(false)};
  $("#rmf").onsubmit=e=>{e.preventDefault();const v=$("#rurl").value.trim();if(v)act("set_remote",{url:v})};
  $("#pt").onclick=()=>{const t=$("#tok").value;if(!t){view("Paste a GitHub token first (Help → Push over HTTPS).");return}act("push_https",{token:t,upstream:!st.up,branch:st.branch})};
  SR.querySelectorAll("[data-a]").forEach(b=>b.onclick=()=>{
    const a=b.dataset.a;
    if(a=="commit")act("commit",{message:$("#msg").value}).then(()=>{$("#msg").value=""});
    else if(a=="push")act("push",{upstream:!st.up,branch:st.branch});
    else act(a);
  });
  $("#open").onsubmit=e=>{e.preventDefault();const v=$("#path").value.trim();
    if(/github\.com|^git@/.test(v)){loadRemote(v);return}
    path=v;rmap=null;LS.set("Path",path);refresh();setTab("tree")};
  $("#nbf").onsubmit=e=>{e.preventDefault();const v=$("#nb").value.trim();if(v){act("new_branch",{branch:v});$("#nb").value=""}};
  $("#cmdf").onsubmit=e=>{e.preventDefault();const v=$("#cmd").value.trim();if(v){act("raw",{cmd:v});$("#cmd").value=""}};

  /* ---- Docker projects: found automatically (running Compose stacks + a scan of your home folder) ---- */
  let dkAt=0,dkBusy=false;
  async function dockerScan(force){
    if(dkBusy||(!force&&Date.now()-dkAt<60000))return;
    dkBusy=true;const box=$("#dklist");if(force||!box.querySelector("[data-dk]"))box.innerHTML='<div class="dim">Scanning…</div>';
    try{
      const j=await post("docker_projects",{});dkAt=Date.now();
      const ps=j.projects||[];
      box.innerHTML=ps.map((p,i)=>'<div class="it dk'+(p.path===path?" on":"")+'" data-dk="'+i+'" title="'+esc(p.path+"\n"+p.files.join(", "))+'">'
        +'<span class="fn">'+esc(p.name)+'</span><span class="dkt">'+p.kinds.map(k=>k==="Compose"?"compose":"docker").join(" · ")+'</span>'
        +(p.total?'<span class="dkt '+(p.running?"up":"")+'">'+p.running+"/"+p.total+" up</span>":"")
        +(p.repo?'<span class="dkt">⎇ '+esc(p.branch||"—")+(p.changed?" ~"+p.changed:"")+"</span>":'<button class="mini" data-dki="'+i+'" title="Run git init here, then open it">track</button>')+"</div>").join("")
        ||'<div class="dim">No Docker projects found'+(j.docker?"":" (Docker is not running or not installed)")+'. '+(j.docker?"":'<button class="mini" onclick="requirementsView(\'docker-access\')">Open Requirements ›</button>')+'</div>';
      if(j.truncated)box.insertAdjacentHTML("beforeend",'<div class="dim">Scan stopped early. Open a folder to add it.</div>');
      box._ps=ps;
    }catch(e){box.innerHTML='<div class="dim">'+esc(e.message||e)+"</div>"}
    dkBusy=false;
  }
  $("#dklist").onclick=async e=>{
    const box=$("#dklist"),ps=box._ps||[];
    const ini=e.target.closest("[data-dki]"),row=e.target.closest("[data-dk]");
    const p=ps[+(ini?ini.dataset.dki:row&&row.dataset.dk)];if(!p)return;
    if(ini){e.stopPropagation();path=p.path;const r=await git("init");const bad=r.exit_code;if(!bad){path=p.path}toast_("init "+p.name,bad?r.stderr:"Now a git repo. Review the files, then commit.");if(bad)return}
    path=p.path;rmap=null;LS.set("Path",path);$("#path").value=path;await refresh();setTab("tree");dkAt=0;dockerScan(true);
  };
  $("#dkr").onclick=()=>dockerScan(true);
  const toast_=(a,m)=>{try{toast(m)}catch{}};
  let lastLog,prevSig=null,prevAB;
  const GL={status:"◉",add:"＋",commit:"●",push:"↑",pull:"↓",fetch:"⇣",stash:"▤",switch:"⎇",branch:"⎇",log:"≡",diff:"±",reset:"↺",init:"✦"};
  const flash=(c,ms)=>{W.classList.remove(c);void W.offsetWidth;W.classList.add(c);setTimeout(()=>W.classList.remove(c),ms)};
  function ambient(a,args,r){
    const raw=(args.cmd||""),t=a=="raw"?raw.replace(/^git\s+/,"").split(/\s+/)[0]:a,R=HOST;
    if(/^push/.test(t))R.style.setProperty("--dy","-100px");else if(t=="pull")R.style.setProperty("--dy","100px");
    if(a=="stash"||/^(git\s+)?(reset|clean|rebase)\b|--force|\s-f\b|branch\s+-D|checkout\s+--|restore\b|stash\s+(drop|clear)/.test(raw))flash("pulse",900);
    if(a=="commit"&&!r.exit_code)flash("bow",2000);
  }
  function typeInto(el,txt){let i=0;const k=Math.max(2,Math.ceil(txt.length/90)),iv=setInterval(()=>{i+=k;el.textContent=txt.slice(0,i);if(i>=txt.length)clearInterval(iv)},16)}
  $("#fclr").onclick=()=>SR.querySelectorAll("#feed .card:not(.pin):not(.run)").forEach(c=>c.remove());
  function keepPins(){[...SR.querySelectorAll("#feed .card.pin")].reverse().forEach(p=>$("#feed").prepend(p))}
  const fx=f=>prevSig?(!(f.name in prevSig)?" slide":prevSig[f.name]!=f.x+f.y?" pulse":""):"";
  function fx2(c){
    const sig={};(st.files||[]).forEach(f=>sig[f.name]=f.x+f.y);
    if(prevSig&&st.branch){const g=Object.keys(prevSig).filter(k=>!(k in sig));
      if(g.length){$("#files").insertAdjacentHTML("beforeend",g.map(k=>'<div class="it gh"><span class="fn">'+esc(k)+"</span></div>").join(""));setTimeout(()=>SR.querySelectorAll("#files .gh").forEach(x=>x.remove()),1000)}}
    prevSig=st.branch?sig:null;
    const conf=(st.files||[]).some(f=>f.x=="U"||f.y=="U"||f.x+f.y=="AA"||f.x+f.y=="DD");
    HOST.dataset.state=!st.branch?"":conf?"conflict":c?"dirty":"clean";pill();
    $("#bar").classList.toggle("sync",!!(path&&st.up&&!c&&!st.ahead&&!st.behind));
    const k=(st.ahead||0)+"/"+(st.behind||0);if(prevAB!==undefined&&k!=prevAB&&$("#ah"))$("#ah").classList.add("step");prevAB=k;
  }
  const ag=$("main aside:last-child");
  $("#files").addEventListener("dragstart",e=>{const it=e.target.closest("[data-i]");if(it)e.dataTransfer.setData("application/x-loom",st.files[+it.dataset.i].name)});
  ag.addEventListener("dragover",e=>{if(e.dataTransfer.types.includes("application/x-loom"))e.preventDefault()});
  ag.addEventListener("drop",e=>{const n=e.dataTransfer.getData("application/x-loom");if(n){e.preventDefault();e.stopPropagation();act("add",{file:n})}});

  // read-only file viewer
  const KW="def class return if elif else for while import from as try except finally with lambda yield async await function const let var new this export default switch case break continue throw catch typeof null true false True False None self fn pub struct impl use mod enum interface type extends implements public private static void int string bool package func go defer range in is not and or del pass raise global";
  const SL="js,mjs,cjs,ts,jsx,tsx,c,h,cpp,hpp,java,go,rs,cs,swift,kt,php,scss,json,jsonc".split(","),HS="py,sh,bash,zsh,rb,yml,yaml,toml,conf,ini,pl,r,mk,gitignore".split(",");
  function hl(code,name){
    const ext=(name.includes(".")?name.split(".").pop():name).toLowerCase();
    let C="(?!)",kw=false;
    if(SL.includes(ext)){C="\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/";kw=true}
    else if(HS.includes(ext)){C="#[^\\n]*";kw=true}
    else if(ext=="css")C="\\/\\*[\\s\\S]*?\\*\\/";
    else if(ext=="html"||ext=="xml"||ext=="svg")C="<!--[\\s\\S]*?-->";
    else return esc(code);
    if(code.length>300000)return esc(code);
    const re=new RegExp("("+C+")|(\"(?:\\\\.|[^\"\\\\\\n])*\"|'(?:\\\\.|[^'\\\\\\n])*'|`(?:\\\\.|[^`\\\\])*`)|(\\b\\d[\\d_.]*\\b)|"+(kw?"(\\b(?:"+KW.split(" ").join("|")+")\\b)":"(?!)"),"g");
    let out="",last=0,m;
    while((m=re.exec(code))){
      out+=esc(code.slice(last,m.index));
      const cls=m[1]?"c":m[2]?"s":m[3]?"n":"k";
      out+='<span class="'+cls+'">'+esc(m[0])+"</span>";last=m.index+m[0].length;
    }
    return out+esc(code.slice(last));
  }
  let fvText="",fvId=0;
  function fvClose(){$("#fv").hidden=true;$("#fvbody").innerHTML="";fvText=""}
  async function openFile(p,h,sz){
    const id=++fvId;fvText="";
    $("#fvn").textContent=p;$("#fvm").textContent="";$("#fvc").hidden=true;
    $("#fvbody").innerHTML='<div class="msg">Loading…</div>';$("#fv").hidden=false;
    let j,err="";
    try{j=rmap?await post("remote_file",{repo:rmap.repo,sha:h,name:p,size:sz,token:$("#tok").value}):await post("file",{path,file:p})}
    catch(e){err=e.message||"could not open file"}
    if(id!=fvId)return;  // a newer file was opened
    const box=$("#fvbody"),msg=t=>box.innerHTML='<div class="msg">'+esc(t)+"</div>";
    if(err){msg("✗ "+err);return}
    $("#fvm").textContent=fmt(j.size)||"empty";
    if(j.kind=="text"){
      fvText=j.text;$("#fvc").hidden=false;
      const n=j.text.split("\n").length;$("#fvm").textContent+=" · "+n+" lines · read-only";
      box.innerHTML='<pre class="gut">'+Array.from({length:n},(_,i)=>i+1).join("\n")+'</pre><pre class="code">'+hl(j.text,p.split("/").pop())+"</pre>";
    }else if(j.kind=="image"){
      box.innerHTML='<div class="img"><img alt=""></div>';const im=box.querySelector("img");
      im.onload=()=>$("#fvm").textContent=im.naturalWidth+"×"+im.naturalHeight+" · "+fmt(j.size)+" · read-only";
      im.src="data:"+j.mime+";base64,"+j.data;
    }else msg(j.kind=="big"?"File is too large to preview ("+fmt(j.size)+").":"Binary file, no preview available.");
  }
  $("#view").addEventListener("click",e=>{const f=e.target.closest(".tf[data-p]");if(f)openFile(f.dataset.p,f.dataset.h,+f.dataset.s||0)});
  $("#fvx").onclick=fvClose;
  $("#fv").addEventListener("mousedown",e=>{if(e.target.id=="fv")fvClose()});
  $("#fvc").onclick=()=>{copy(fvText);$("#fvc").textContent="Copied ✓";setTimeout(()=>$("#fvc").textContent="Copy",1200)};

  // graph
  const col=l=>["var(--ac)","var(--ac2)","#f5c542","#bd93f9","#ff79c6"][l%5];
  const ago=iso=>{const s=(Date.now()-new Date(iso))/1000;if(!(s>=0))return"";const u=[[31536000,"year"],[2592000,"month"],[604800,"week"],[86400,"day"],[3600,"hour"],[60,"minute"]];
    for(const[n,w]of u)if(s>=n){const k=Math.floor(s/n);return k+" "+w+(k>1?"s":"")+" ago"}return"just now"};
  async function showGraph(){
    let cs;
    if(rmap){
      const want=rmap;view("Loading commits for "+rmap.repo+" …");
      let j,err="";try{j=await post("remote_graph",{repo:rmap.repo,branch:rmap.branch,token:$("#tok").value})}catch(e){err=e.message}
      if(tab!="graph"||rmap!==want)return;  // user moved on while we were loading
      if(err){view("✗ "+err);return}
      cs=j.commits.map(c=>({...c,t:ago(c.t)}));if(!cs.length){view("No commits");return}
    }else{
      if(!path){view("Open a repo first.");return}
      const r=await git("graphlog");if(r.exit_code||!r.stdout.trim()){view(r.stderr||"No commits yet");return}
      cs=r.stdout.split("\n").filter(Boolean).map(l=>{const [h,p,d,s,a,t]=l.split("\x1f");return{h,p:p?p.split(" "):[],d,s,a,t}});
    }
    const idx={};cs.forEach((c,i)=>idx[c.h]=i);let lanes=[],mx=0;
    cs.forEach(c=>{let i=lanes.indexOf(c.h);if(i<0){i=lanes.indexOf(null);if(i<0)i=lanes.length}
      lanes.forEach((x,j)=>{if(x===c.h&&j!=i)lanes[j]=null});c.l=i;lanes[i]=c.p[0]||null;
      c.p.slice(1).forEach(q=>{if(!lanes.includes(q)){let j=lanes.indexOf(null);if(j<0)j=lanes.length;lanes[j]=q}});mx=Math.max(mx,i)});
    const RH=34,X=l=>16+l*22,Y=i=>20+i*RH,tx=X(mx)+26;let ed="",nd="";
    cs.forEach((c,i)=>c.p.forEach(q=>{const j=idx[q];if(j==null)return;const P=cs[j],m=(Y(i)+Y(j))/2;
      ed+='<path class="ed" pathLength="1" style="animation-delay:'+i*40+'ms" stroke="'+col(Math.max(c.l,P.l))+'" d="M'+X(c.l)+" "+Y(i)+"C"+X(c.l)+" "+m+","+X(P.l)+" "+m+","+X(P.l)+" "+Y(j)+'"/>'}));
    cs.forEach((c,i)=>{const refs=(c.d||"").split(", ").filter(Boolean),tg=refs.filter(x=>x.startsWith("tag: ")).map(x=>x.slice(5)),br=refs.filter(x=>!x.startsWith("tag: ")).map(x=>x.replace("HEAD -> ","⎇ "));
      const cx=X(c.l),cy=Y(i);
      nd+='<g class="nd" style="animation-delay:'+i*40+'ms" data-m="'+esc(c.s+" — "+c.a+", "+c.t)+'"><circle class="ring" cx="'+cx+'" cy="'+cy+'" r="5" stroke="'+col(c.l)+'"/><circle cx="'+cx+'" cy="'+cy+'" r="5" fill="'+col(c.l)+'"/>'
        +(tg.length?'<g transform="translate('+(cx+9)+","+(cy-9)+')" fill="none" stroke="#f5c542" stroke-width="1.5"><circle r="3.5"/><circle cx="4" r="3.5"/></g>':"")
        +'<text x="'+tx+'" y="'+(cy+4)+'"><tspan fill="var(--dim)">'+c.h.slice(0,7)+"  </tspan>"+esc(c.s.slice(0,60))+'<tspan fill="var(--ac2)">'+esc(br.map(x=>"  "+x).join(""))+'</tspan><tspan fill="#f5c542">'+esc(tg.map(x=>"  ⌘ "+x).join(""))+"</tspan></text></g>"});
    $("#view").innerHTML='<svg class="gs" width="'+(tx+560)+'" height="'+(cs.length*RH+30)+'">'+ed+nd+"</svg>";
  }
  const wh=$("#whisper");
  $("#view").addEventListener("mouseover",e=>{const g=e.target.closest("[data-m]");wh.textContent=g?g.dataset.m:"";wh.style.opacity=g?1:0});
  $("#view").addEventListener("mousemove",e=>{wh.style.transform="translate("+(e.clientX+14)+"px,"+(e.clientY+14)+"px)"});
  $("#view").addEventListener("mouseleave",()=>wh.style.opacity=0);

  // reflog
  async function showReflog(){
    if(rmap){view("Reflog only exists for local repos. Open a folder path to see it.");return}
    if(!path){view("Open a repo first.");return}
    const r=await git("reflog");if(r.exit_code||!r.stdout.trim()){view(r.stderr||"No reflog yet");return}
    const L=r.stdout.split("\n").filter(Boolean).map(l=>l.split("\x1f")),ri=L.findIndex(x=>/^reset/.test(x[2])),g=ri>=0?ri+1:-1;
    $("#view").innerHTML='<div class="tr"><div class="dim">Reflog: click an entry to create a branch there (nothing is overwritten).</div>'
      +L.map((x,i)=>'<div class="rl'+(i==g?" found":"")+'" data-h="'+esc(x[0])+'"><b>'+esc(x[0].slice(0,7))+"</b> "+esc(x[1])+" "+esc(x[2])+"<small>"+esc(x[3])+"</small></div>").join("")+"</div>";
  }
  $("#view").addEventListener("click",e=>{const r=e.target.closest(".rl");if(r)act("raw",{cmd:"branch recovered-"+r.dataset.h.slice(0,7)+" "+r.dataset.h})});

  // compare: this repo vs another folder / file
  let cmpIn={other:LS.get("Other"),target:"",eol:true},cmp=null,cmpSkip=new Set(),rv=null;
  const GRP=[["changed","Different"],["only_b","Only in other"],["only_a","Only in this repo"]];
  const GBTN={changed:'<button class="btn ghost" data-k="take">Take other</button><button class="btn ghost" data-k="join">Join both</button>',
    only_b:'<button class="btn ghost" data-k="take">Copy into repo</button>',only_a:'<button class="btn ghost" data-k="del">Delete from repo</button>'};
  function showCompare(){
    if(rmap){view("Compare works on local repos. Open a folder path first.");return}
    if(!path){view("Open a repo first.");return}
    drawCmp()}
  async function runCmp(note){
    if(!cmpIn.other){drawCmp("Enter the other folder or file path.");return}
    LS.set("Other",cmpIn.other);drawCmp("Comparing …",true);
    try{cmp=await post("compare",{path,...cmpIn});drawCmp(note)}
    catch(e){cmp=null;drawCmp("✗ "+e.message)}}
  function crows(g,list){
    return list.map(x=>{
      const sz=g=="changed"?fmt(x.sa)+" → "+fmt(x.sb):fmt(g=="only_b"?x.sb:x.sa);
      const b=g=="changed"?(x.bin?'<small>binary</small>':'<button class="btn ghost" data-k="review">Review &amp; merge</button>')+'<button class="btn ghost" data-k="take">Take other</button>'
        :g=="only_b"?(x.bin?'<small>binary</small>':'<button class="btn ghost" data-k="review">Preview</button>')+'<button class="btn ghost" data-k="take">Copy in</button>'
        :'<button class="btn ghost" data-k="view">View</button><button class="btn ghost" data-k="del">Delete</button>';
      return '<div class="cr" data-g="'+g+'" data-r="'+esc(x.p)+'"><input type="checkbox" data-k="sel"><span class="fn" title="'+esc(x.p)+'">'+esc(x.p)+'</span><small>'+esc(sz)+'</small>'+b
        +'<button class="btn ghost" data-k="skip">'+(g=="changed"?"Keep mine":g=="only_a"?"Keep":"Skip")+"</button></div>"}).join("")}
  function drawCmp(note,busy){
    if(tab!="compare")return;
    let h='<div class="tr cmp"><div class="dim">Compare this repo with another folder (or one file). The other side is never changed. Results are written to this repo, and overwritten files are backed up to ~/.loom-backups first.</div>'
     +'<form id="cmpf" class="row"><input id="cmpo" placeholder="/path/to/other/folder  or  /path/to/file.py" value="'+esc(cmpIn.other)+'"><button type="button" class="btn pick" data-for="cmpo" data-files="1" title="Browse folders and files">📁 Browse</button><input id="cmpt" placeholder="repo file name (if other is a file)" value="'+esc(cmpIn.target)+'" style="max-width:250px"><button class="btn pri">Compare</button></form>'
     +'<label class="dim"><input type="checkbox" id="cmpe"'+(cmpIn.eol?" checked":"")+'>Ignore line-ending differences (CRLF vs LF)</label><div id="cmpmsg" class="dim">'+esc(note||"")+"</div>";
    if(cmp&&!busy){
      h+='<div class="dim">'+cmp.changed.length+" different · "+cmp.only_b.length+" only in other · "+cmp.only_a.length+" only in this repo · "+cmp.same+" identical</div>";
      if(!cmp.changed.length&&!cmp.only_a.length&&!cmp.only_b.length)h+='<div class="dim">✓ Nothing differs.</div>';
      for(const[g,t]of GRP){const l=cmp[g].filter(x=>!cmpSkip.has(g+":"+x.p));if(!l.length)continue;
        h+='<div class="cg" data-g="'+g+'"><input type="checkbox" data-k="all" title="Select all"><span>'+t+" · "+l.length+'</span><span class="sp"></span>'+GBTN[g]+"</div>"+crows(g,l)}}
    $("#view").innerHTML=h+"</div>";
    $("#cmpf").onsubmit=e=>{e.preventDefault();cmpIn={other:$("#cmpo").value.trim(),target:$("#cmpt").value.trim(),eol:$("#cmpe").checked};cmpSkip.clear();runCmp()}}
  async function cmpApply(items){
    try{const j=await post("apply",{path,other:cmpIn.other,items});
      const bad=j.results.filter(x=>!x.ok),ok=j.results.length-bad.length;
      await runCmp((ok?"✓ "+ok+" file"+(ok>1?"s":"")+" updated"+(j.backup?" · backup in "+j.backup:""):"")+(bad.length?" ✗ failed: "+bad.map(x=>x.p+" ("+x.err+")").join("; "):""));
      refresh()}
    catch(e){drawCmp("✗ "+e.message)}}
  function bulk(g,k){
    const ps=[...SR.querySelectorAll('.cr[data-g="'+g+'"]')].filter(r=>r.querySelector("[data-k=sel]").checked).map(r=>r.dataset.r);
    if(!ps.length){$("#cmpmsg").textContent="Tick some files first.";return}
    const v={take:"Replace / copy in "+ps.length+" file(s) with the other side's version",join:"Join both sides' lines in "+ps.length+" file(s)",del:"Delete "+ps.length+" file(s) from this repo"}[k];
    if(confirm(v+"? Originals are backed up first."))cmpApply(ps.map(rel=>({rel,mode:k=="del"?"delete":k})))}
  $("#view").addEventListener("click",e=>{
    const t=e.target.closest(".cmp [data-k]");if(!t||!cmp)return;
    const k=t.dataset.k,row=t.closest(".cr"),grp=t.closest(".cg");
    if(k=="sel")return;
    if(k=="all"){SR.querySelectorAll('.cr[data-g="'+grp.dataset.g+'"] [data-k=sel]').forEach(c=>c.checked=t.checked);return}
    if(grp){bulk(grp.dataset.g,k);return}
    const g=row.dataset.g,p=row.dataset.r;
    if(k=="skip"){cmpSkip.add(g+":"+p);row.remove()}
    else if(k=="review")review(p);
    else if(k=="view")openFile(p,"",0);
    else if(k=="take")cmpApply([{rel:p,mode:"take"}]);
    else if(k=="del"){if(confirm("Delete "+p+" from this repo? A backup is kept."))cmpApply([{rel:p,mode:"delete"}])}});

  // line-by-line review & merge
  const nl=s=>s&&!s.endsWith("\n")?s+"\n":s;
  function merged(){
    return rv.ops.map((o,i)=>{const[t,i1,i2,j1,j2]=o,A=rv.a.slice(i1,i2).join(""),B=rv.b.slice(j1,j2).join(""),c=t=="equal"?"a":rv.ch[i];
      return c=="a"?A:c=="b"?B:nl(A)+B}).reduce((s,x)=>s&&x&&!s.endsWith("\n")?s+"\n"+x:s+x,"")}
  function rvUpdate(){$("#cms").disabled=!rv||merged()===rv.a.join("")}
  function rvSet(i,c){rv.ch[i]=c;const hk=$('#cmbody .hk[data-i="'+i+'"]');hk.dataset.ch=c;hk.querySelectorAll("[data-c]").forEach(b=>b.classList.toggle("on",b.dataset.c==c))}
  const ltxt=t=>esc(t.replace(/\r?\n$/,""));
  const lns=(ls,s)=>ls.length?ls.map((t,k)=>"<div><i>"+(s+k+1)+"</i>"+ltxt(t)+"</div>").join(""):'<div class="dim">(no lines)</div>';
  function ctx(i1,ls,first,end){let o="",p=-1;const n=ls.length,gap=c=>c>0?'<div class="cx">⋯ '+c+" unchanged line"+(c>1?"s":"")+"</div>":"";
    for(let q=0;q<n;q++)if((q<3&&!first)||(q>=n-3&&!end)){o+=gap(q-p-1)+'<div class="cx"><i>'+(i1+q+1)+"</i>"+ltxt(ls[q])+"</div>";p=q}
    return o+gap(n-1-p)}
  async function review(rel){
    const body=$("#cmbody");rv=null;$("#cmn").textContent=rel;$("#cmm").textContent="";$("#cms").disabled=true;
    body.innerHTML='<div class="msg">Loading…</div>';$("#cm").hidden=false;
    let j;try{j=await post("compare_file",{path,other:cmpIn.other,rel})}catch(e){body.innerHTML='<div class="msg">✗ '+esc(e.message)+"</div>";return}
    if(j.kind!="text"){body.innerHTML='<div class="msg">This file is binary, not UTF-8 text, or too big for a line view.<br>Use <b>Take other</b> or <b>Keep mine</b> from the list.</div>';return}
    const n=j.ops.filter(o=>o[0]!="equal").length;
    if(!n){body.innerHTML='<div class="msg">Only line endings differ.<br>Use <b>Take other</b> from the list if you want the other version.</div>';return}
    rv={rel,a:j.a,b:j.b,ops:j.ops,base:j.base,ch:j.ops.map(()=>"a")};
    $("#cmm").textContent=n+" change"+(n>1?"s":"")+" · pick a side for each, then Save merge";
    let k=0,h="";const last=j.ops.length-1;
    j.ops.forEach((o,i)=>{const[t,i1,i2,j1,j2]=o;
      if(t=="equal"){h+=ctx(i1,j.a.slice(i1,i2),i==0,i==last);return}
      k++;h+='<div class="hk" data-i="'+i+'" data-ch="a"><div class="hh"><b>Change '+k+" / "+n+"</b><small>repo "+(i2>i1?"L"+(i1+1)+"-"+i2:"—")+" · other "+(j2>j1?"L"+(j1+1)+"-"+j2:"—")+'</small><span class="sp"></span>'
        +'<button data-c="a" class="on">Keep repo</button><button data-c="b">Take other</button><button data-c="ab">Both</button></div>'
        +'<div class="sd ra" data-l="repo (this folder)">'+lns(j.a.slice(i1,i2),i1)+'</div><div class="sd rb" data-l="other">'+lns(j.b.slice(j1,j2),j1)+"</div></div>"});
    body.innerHTML=h;body.scrollTop=0}
  $("#cmbody").addEventListener("click",e=>{const b=e.target.closest("[data-c]");if(!b||!rv)return;rvSet(+b.closest(".hk").dataset.i,b.dataset.c);rvUpdate()});
  SR.querySelectorAll("#cm [data-v]").forEach(b=>b.onclick=()=>{if(!rv)return;rv.ops.forEach((o,i)=>{if(o[0]!="equal")rvSet(i,b.dataset.v)});rvUpdate()});
  $("#cms").onclick=async()=>{if(!rv)return;const r=rv,content=merged();$("#cm").hidden=true;await cmpApply([{rel:r.rel,mode:"merge",content,base:r.base}])};
  $("#cmx").onclick=()=>$("#cm").hidden=true;
  $("#cm").addEventListener("mousedown",e=>{if(e.target.id=="cm")$("#cm").hidden=true});

  // palette, zen, weave
  const zen=()=>W.classList.toggle("zen");
  const click=a=>()=>$("[data-a="+a+"]").click(),tabTo=t=>()=>setTab(t);
  const ACTS=[{n:"Commit",k:"KeyC",f:click("commit")},{n:"Push",k:"KeyP",f:click("push")},{n:"Pull",k:"KeyL",f:click("pull")},{n:"Fetch",k:"KeyF",f:click("fetch")},
    {n:"Add all",k:"KeyA",f:click("add_all")},{n:"Stash",k:"KeyS",f:click("stash")},{n:"Show diff",k:"KeyD",f:tabTo("diff")},{n:"Show graph",k:"KeyG",f:tabTo("graph")},
    {n:"Show tree",k:"KeyT",f:tabTo("tree")},{n:"Show reflog",k:"KeyR",f:tabTo("reflog")},{n:"Show compare",k:"KeyO",f:tabTo("compare")},{n:"Toggle Zen Loom",k:"KeyZ",f:zen},{n:"Toggle light / dark",k:"KeyM",f:flip},{n:"Help",k:"KeyH",f:()=>hp(true)}];
  let sel=0,shown=[];
  const score=(q,s)=>{q=q.toLowerCase();s=s.toLowerCase();let i=0,sc=0;for(const ch of q){const j=s.indexOf(ch,i);if(j<0)return -1;sc+=j==i?3:1;i=j+1}return sc};
  function palRender(){
    const q=$("#pq").value.trim(),rc=JSON.parse(LS.get("Recent")||"[]");
    shown=ACTS.map(a=>({a,s:q?score(q,a.n):0})).filter(x=>x.s>=0).map(x=>({a:x.a,s:x.s+(rc.includes(x.a.n)?20-rc.indexOf(x.a.n):0)})).sort((x,y)=>y.s-x.s).map(x=>x.a);
    sel=Math.min(sel,Math.max(0,shown.length-1));
    $("#pl").innerHTML=shown.map((a,i)=>'<div class="'+(i==sel?"on":"")+'" data-n="'+i+'"><span>'+esc(a.n)+"</span><small>Alt+"+a.k.slice(3)+"</small></div>").join("")||'<div class="dim">No match</div>';
  }
  function pal(v){$("#pal").hidden=!v;if(v){$("#pq").value="";sel=0;palRender();$("#pq").focus()}}
  function runAct(a){const rc=JSON.parse(LS.get("Recent")||"[]").filter(x=>x!=a.n);rc.unshift(a.n);LS.set("Recent",JSON.stringify(rc.slice(0,8)));a.f()}
  $("#pq").oninput=()=>{if($("#pq").value.trim().toLowerCase()=="loom"){pal(false);weave();return}sel=0;palRender()};
  $("#pq").onkeydown=e=>{if(e.key=="ArrowDown"||e.key=="ArrowUp"){e.preventDefault();sel=(sel+(e.key=="ArrowDown"?1:-1)+shown.length)%shown.length;palRender()}
    else if(e.key=="Enter"&&shown[sel]){pal(false);runAct(shown[sel])}};
  $("#pl").onclick=e=>{const d=e.target.closest("[data-n]");if(d){pal(false);runAct(shown[+d.dataset.n])}};
  $("#pal").onclick=e=>{if(e.target.id=="pal")pal(false)};
  function weave(){const o=document.createElement("div");o.id="weave";let s='<svg viewBox="0 0 100 100" preserveAspectRatio="none">';
    for(let i=0;i<=20;i++)s+='<line pathLength="1" x1="0" x2="100" y1="'+i*5+'" y2="'+i*5+'" style="animation-delay:'+i*60+'ms"/><line class="wv" pathLength="1" y1="0" y2="100" x1="'+i*5+'" x2="'+i*5+'" style="animation-delay:'+(1200+i*60)+'ms"/>';
    o.innerHTML=s+"</svg>";W.append(o);setTimeout(()=>o.remove(),3600)}
  let lastEsc=0;
  addEventListener("keydown",e=>{
    if(!on())return;
    if(e.key=="?"){const t=e.composedPath()[0];if(!/INPUT|TEXTAREA|SELECT/.test(t&&t.tagName||"")){hp(true);return}}
    if(e.key=="Escape"){
      hp(false);
      if(fbOpen()){fbClose();return}
      if(!$("#cm").hidden){$("#cm").hidden=true;return}if(!$("#fv").hidden){fvClose();return}
      if(!$("#pal").hidden){pal(false);return}
      if(W.classList.contains("zen")){zen();return}
      const n=Date.now();if(n-lastEsc<500){setTab("diff");hp(false)}lastEsc=n;
    }else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()=="k"){e.preventDefault();pal($("#pal").hidden)}
    else if(e.altKey&&!e.ctrlKey&&!e.metaKey){const a=ACTS.find(x=>x.k==e.code);if(a){e.preventDefault();runAct(a)}}
  });

  /* ---- folder picker: browse the machine instead of copy-pasting paths ---- */
  let fbCur="",fbUp=null,fbSel="",fbFiles=false,fbTarget=null,fbHome="";
  const fbOpen=()=>!$("#fb").hidden;
  function fbClose(){$("#fb").hidden=true;fbTarget=null}
  async function fbGo(p){
    try{
      const j=await post("browse",{path:p,files:fbFiles,hidden:$("#fbhid").checked});
      fbCur=j.path;fbUp=j.parent;fbHome=j.home;fbSel="";LS.set("Browse",j.path);
      $("#fbp").value=j.path=="@drives"?"This PC":j.path;$("#fbu").disabled=fbUp==null;
      const row=(c,ic,n,x,sm)=>'<div class="it'+c+'" data-n="'+esc(n)+'" data-t="'+x+'"><span>'+ic+'</span><span class="fn">'+esc(n)+'</span>'+(sm?"<small>"+esc(sm)+"</small>":"")+"</div>";
      $("#fbl").innerHTML=j.dirs.map(d=>row(d.git?" git":"","📁",d.n,"d",d.git?"git repo":"")).join("")
        +j.files.map(f=>row("","📄",f.n,"f",fmt(f.s))).join("")||'<div class="msg">No sub-folders here.<br>Press Select to use this folder.</div>';
      fbLabel();
    }catch(e){$("#fbl").innerHTML='<div class="msg">✗ '+esc(e.message)+"</div>"}
  }
  function fbLabel(){$("#fbs").textContent=fbSel?"file: "+fbSel.split(/[\\/]/).pop():"this folder";$("#fbs").title=fbSel||fbCur}
  const fbJoin=n=>fbCur.replace(/[\\/]+$/,"")+(/^[A-Za-z]:\\/.test(fbCur)||fbCur.includes("\\")?"\\":"/")+n;
  function fbShow(target,files){
    fbTarget=target;fbFiles=files;$("#fb").hidden=false;
    const v=target.value.trim(),local=v&&!/github\.com|^git@/.test(v)&&/^([\/~]|[A-Za-z]:)/.test(v);
    fbGo(local?v:LS.get("Browse"));
  }
  SR.addEventListener("click",e=>{const b=e.target.closest(".pick");if(b){e.preventDefault();fbShow($("#"+b.dataset.for),!!b.dataset.files)}});
  $("#fbl").onclick=e=>{const r=e.target.closest("[data-n]");if(!r)return;
    if(r.dataset.t=="d"){fbGo(fbJoin(r.dataset.n));return}
    const was=r.classList.contains("on");$("#fbl .on")?.classList.remove("on");
    fbSel=was?"":fbJoin(r.dataset.n);if(!was)r.classList.add("on");fbLabel()};
  $("#fbl").ondblclick=e=>{const r=e.target.closest('[data-t="f"]');if(r){fbSel=fbJoin(r.dataset.n);$("#fbok").click()}};
  $("#fbu").onclick=()=>{if(fbUp!=null)fbGo(fbUp)};
  $("#fbhome").onclick=()=>fbGo(fbHome);
  $("#fbhid").onchange=()=>fbGo(fbCur);
  $("#fbp").onkeydown=e=>{if(e.key=="Enter"){e.preventDefault();fbGo($("#fbp").value.trim())}};
  $("#fbx").onclick=fbClose;
  $("#fb").addEventListener("mousedown",e=>{if(e.target.id=="fb")fbClose()});
  $("#fbok").onclick=()=>{
    const t=fbTarget,v=fbSel||fbCur;if(!t||v=="@drives"){return}
    fbClose();t.value=v;t.form&&t.form.requestSubmit()};

  // ---- life cycle: poll only while the Loom view is showing
  let T1, T2, first = true;
  function timers() {
    clearInterval(T1); clearInterval(T2);
    T1 = setInterval(() => { on() ? tick() : clearInterval(T1); }, 1000);
    T2 = setInterval(() => { on() ? refresh() : clearInterval(T2); }, 8000);
  }
  return { open(want) {
    timers(); pill(); refresh(); dockerScan();
    if (want) setTab(want);
    else if (first && path) setTab("tree");
    first = false;
  }, cur: () => tab };
}
