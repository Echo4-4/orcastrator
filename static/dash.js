const H=h=>{const t=document.createElement("template");t.innerHTML=h.trim();return t.content.firstChild};
const LOGO='<svg viewBox="0 0 32 32"><path d="M2 18c4-9 11-12 20-11 3 .4 6 2 8 5-3-1-5 0-6 2-2 4-6 8-12 8-5 0-8-1-10-4z" fill="#e8f1f4"/><path d="M2 18c4-9 11-12 20-11-4 2-7 5-9 9-3 1-8 1-11 2z" fill="#8b6cff"/><circle cx="21" cy="12" r="1.3" fill="#15112b"/></svg>';
const theme=t=>{document.documentElement.dataset.theme=t;try{localStorage.setItem("orca.theme",t)}catch{}};
theme((()=>{try{return localStorage.getItem("orca.theme")}catch{}})()||"dark");
const tsw=()=>{const w=el("div",{class:"tsw",role:"group","aria-label":"Theme"});const draw=()=>w.replaceChildren(...[["light","☀ Light"],["dark","☾ Dark"]].map(([k,l])=>el("button",{class:document.documentElement.dataset.theme===k?"on":"",onclick:()=>{theme(k);document.querySelectorAll(".tsw").forEach(x=>x._d())}},l)));w._d=draw;draw();return w};
const isAws=p=>(p.provider||"aws")==="aws";
async function loadData(){S.pd={};await Promise.all(S.projects.filter(isAws).map(async p=>{try{const r=await api("GET","/project/"+p.id);S.pd[p.id]={g:r.graph,an:r.analysis}}catch{}}))}
const cnt=(g,t)=>g.nodes.filter(n=>n.type===t).length;
const sevOf=(an,id)=>{const i=(an?.issues||[]).filter(x=>x.node===id);return i.some(x=>x.sev==="error")?"bad":i.length?"wn":"ok"};
const LBL={ok:"Valid",wn:"Warning",bad:"Error"};
const openAws=()=>{const p=S.projects.find(isAws);p?openProject(p.id).catch(fail):hub(S.schemas.aws)};
const lk=(i,name,sub,tip,badge,c,tool)=>`<div class="cd lk ${tool?"tool":""}" style="--i:${i};--c:${c}" data-tip="${tip}" aria-disabled="true"><span class="tag2">${badge}</span><div class="body"><h3>${name}</h3><div class="mut">${sub}</div></div><span class="lock">🔒</span>${tool?'<div class="bar"><i></i></div>':""}</div>`;
goHome=async function(){
  show("home"); await loadData();
  const pd=Object.values(S.pd),res=pd.reduce((a,x)=>a+x.g.nodes.length,0),iss=pd.reduce((a,x)=>a+(x.an?.issues?.length||0),0);
  const nav=(n,x="",c="")=>`<button class="nav ${c}" data-n="${n}">${n}${x}</button>`;
  const rows=S.projects.map((p,i)=>{const d=S.pd[p.id];return `<tr class="r" style="--i:${i}"><td>${p.name||p.id}</td><td>${isAws(p)?"AWS":p.provider}</td><td>${d?d.g.nodes.length:"–"}</td><td>${d?`<span class="st ${d.an?.errors?"bad":d.an?.issues?.length?"wn":"ok"}">${d.an?.errors?d.an.errors+" errors":d.an?.issues?.length?d.an.issues.length+(d.an.issues.length===1?" warning":" warnings"):"Clean"}</span>`:"–"}</td><td style="white-space:nowrap"><button data-open="${p.id}">Open</button> <button class="del" data-del="${p.id}" data-nm="${(p.name||p.id).replace(/"/g,"")}">Delete</button></td></tr>`}).join("")||`<tr><td colspan=5 style="color:var(--hd)">No projects yet. Start one from the AWS card.</td></tr>`;
  $("#home").replaceChildren(H(`<nav class="sb"><div class="logo">${LOGO}<div><b>Orcastrator</b><small>by Echo404${S.version?` · <span class="sbver" title="Orcastrator version">v${S.version}</span>`:""}</small></div></div><div class="grp">Overview</div>${nav("Home","","on")}<div class="grp">Cloud</div>${nav("AWS")}${nav("Servers")}${nav("Azure","<em>Soon</em>","lk")}${nav("GCP","<em>Soon</em>","lk")}<div class="grp">Echo404 tools</div>${nav("Orca")}${nav("Loom").replace(">Loom",'><span><img class="cl" src="/static/icons/loom/logo.svg" alt="">Loom</span>')}<div class="grp">Others</div>${nav("Requirements")}${nav("Help")}</nav>`),
  H(`<main class="mn hm"><div class="top"><span class="crumb">Home / <b>Overview</b></span><button class="srch">Search…  ⌘K</button><span id="th"></span></div>
  <h1>Welcome back,<br>Echo404</h1><div class="sub">Last update: ${new Date().toLocaleTimeString()}</div>
  <div class="strip">${(()=>{const v=S.env?.terraform,m=v&&v.match(/^(terraform|opentofu)\s+(.*)$/i);return v?`<span>${m?m[1]:"Terraform"}<b>${m?m[2]:v}</b></span>`:`<span class="rq-miss" data-n="Requirements" title="Terraform is not installed. Open Requirements.">Terraform<b>not installed</b><u>Fix ›</u></span>`})()}<span>AWS projects<b>${pd.length}</b></span><span>Resources<b>${res}</b></span><span>Open issues<b>${iss}</b></span></div>
  <div class="cards"><div class="cd on" style="--i:0;--c:#FF9900"><h3>AWS</h3><div class="big">${pd.length}</div><div class="mut">project${pd.length===1?"":"s"} · ${res} resources · ${iss} issue${iss===1?"":"s"}</div><button class="go" data-n="AWS">Open AWS →</button></div>
  ${lk(1,"Azure","Cloud provider","Azure integration coming in v2.0.","Coming Soon","#3a96ff")}${lk(2,"Google Cloud","Cloud provider","GCP integration coming in v2.0.","Coming Soon","#34a853")}
  <div class="cd on" style="--i:3;--c:#22b8c7"><h3><img class="cl" src="/static/icons/docker/logo.svg" alt="">Orca</h3><div class="mut">Docker containerization</div><div class="mut" style="margin-top:12px">Containers, images, volumes, networks and stacks. Starts when you open it.</div><button class="go" data-n="Orca">Open Orca →</button></div><div class="cd on" style="--i:4;--c:#b779ff"><h3><img class="cl" src="/static/icons/loom/logo.svg" alt="">Loom</h3><div class="mut">Git &amp; GitHub web UI</div><div class="mut" style="margin-top:12px">Commit, sync, rebase and resolve conflicts. Pull requests, Actions, issues and releases with Login with GitHub. Built in.</div><button class="go" data-n="Loom">Open Loom →</button></div></div>
  <div class="sec2">Your projects</div><table class="t"><tr><th>Name</th><th>Platform</th><th>Resources</th><th>Status</th><th></th></tr>${rows}</table></main>`));
  $("#th").replaceWith(tsw());$(".srch").onclick=search;
  reqLoad(true).then(d=>{const n=d.summary.missing_features,b=$("#home").querySelector('.sb [data-n="Requirements"]');if(n&&b)b.insertAdjacentHTML("beforeend",`<em class="rq-badge">${n}</em>`)}).catch(()=>{});
  $("#home").querySelectorAll("[data-open]").forEach(b=>b.onclick=()=>openProject(b.dataset.open).catch(fail));
  $("#home").querySelectorAll("[data-del]").forEach(b=>b.onclick=async()=>{if(!confirm(`Delete project "${b.dataset.nm}"? Local files are removed; real AWS resources are not touched.`))return;try{await api("DELETE","/project/"+b.dataset.del);if(S.pid===b.dataset.del){S.pid=null;S.g=null}await refreshProjects();goHome()}catch(e){fail(e)}});
  $("#home").querySelectorAll("[data-n]").forEach(b=>b.onclick=()=>{const n=b.dataset.n;if(n==="AWS")openAws();else if(n==="Servers")serversView();else if(n==="Requirements")requirementsView();else if(n==="Orca")orcaView();else if(n==="Loom")loomView();else if(n==="Help")helpView()});
};
function search(){
  if($("#k"))return;
  const m=H(`<div id="k"><div><input placeholder="Search projects…" style="width:100%"><div></div></div></div>`),q=m.querySelector("input"),out=q.nextSibling;
  const draw=()=>out.replaceChildren(...[{name:"New AWS project",go:()=>hub(S.schemas.aws)},{name:"Open Orca (Docker panel)",go:()=>orcaView()},{name:"Open Loom (Git & GitHub)",go:()=>loomView()},{name:"Open Help",go:()=>helpView()},{name:"Open Requirements",go:()=>requirementsView()},...S.projects.filter(isAws).map(p=>({name:p.name||p.id,go:()=>openProject(p.id).catch(fail)}))].filter(x=>x.name.toLowerCase().includes(q.value.toLowerCase())).map(x=>el("button",{style:"display:block;width:100%;margin-top:8px;text-align:left",onclick:()=>{m.remove();x.go()}},x.name)));
  q.oninput=draw;m.onclick=e=>{if(e.target===m)m.remove()};document.body.append(m);draw();q.focus();
}
addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="k"){e.preventDefault();if($("#home").classList.contains("on"))search()}if(e.key==="Escape")$("#k")?.remove()});
/* ---- AWS section: sub-nav + real-data views ---- */
$("#brand").replaceChildren(el("span",{},"← Home"));$("#brand").onclick=$("#homebtn").onclick=async()=>{await save();await refreshProjects();goHome()};$("#homebtn").remove();
$("header .sp").before(tsw());
document.querySelector("header").after(Object.assign(el("nav",{id:"subnav"}),{}));$("#app").append(el("div",{id:"awsview"}));
const TABS2=[["ov","Overview"],["arch","Architecture"],["res","Resources"],["sec","Security & IAM"]];S.atab="ov";
function setTab(t){S.atab=t;$("#app").classList.toggle("av",t!=="arch");if(t==="arch"&&S.needFit){S.needFit=false;requestAnimationFrame(()=>fit())}$("#subnav").replaceChildren(...TABS2.map(([k,l])=>el("button",{class:S.atab===k?"on":"",onclick:()=>setTab(k)},l)));renderAws()}
const lbl=n=>S.types[n.type]?.label||n.type,cfg=n=>n.attrs.instance_type||n.attrs.instance_class||n.attrs.cidr_block||n.attrs.bucket||n.attrs.engine||"–";
const trow=(n,i)=>`<tr class="r${n.type==="aws_security_group"?" clk":""}" style="--i:${i}"${n.type==="aws_security_group"?` data-sg="${n.id}" title="Click to view this security group's settings"`:""}><td>${n.name}</td><td>${lbl(n)}</td><td>${S.g.settings.region||""}</td><td><span class="st ${sevOf(S.an,n.id)}">${LBL[sevOf(S.an,n.id)]}</span></td><td>${cfg(n)}${n.type==="aws_instance"?` <button class="lnk" data-srv="${n.name}">Server ›</button>`:""}</td></tr>`;
const tbl=ns=>`<table class="t"><tr><th>Resource</th><th>Service</th><th>Region</th><th>Status</th><th>Config</th></tr>${ns.map(trow).join("")||'<tr><td colspan=5>Nothing here yet. Add resources on the Architecture tab.</td></tr>'}</table>`;
function renderAws(){
  const v=$("#awsview");if(!v||!S.g||S.atab==="arch")return;
  try{renderAws0(v)}finally{v.querySelectorAll("[data-sg]").forEach(r=>r.onclick=()=>sgPanel(r.dataset.sg))}
}
function renderAws0(v){
  const ns=S.g.nodes.filter(n=>!String(n.type).startsWith("orca_")),is=S.an?.issues||[],bad=is.filter(i=>i.sev==="error").length;
  const ok=ns.length?Math.round(100*ns.filter(n=>sevOf(S.an,n.id)==="ok").length/ns.length):100,reg=S.g.settings.region||"–";
  const byType={};ns.forEach(n=>byType[lbl(n)]=(byType[lbl(n)]||0)+1);const mx=Math.max(1,...Object.values(byType));
  const stat=(l,n,c="")=>`<div class="ac ${c}"><h4>${l}</h4><div class="n">${n}</div></div>`;
  if(S.atab==="res"){v.innerHTML=`<div class="ac">${tbl(ns)}</div>`;v.querySelectorAll("[data-srv]").forEach(b=>b.onclick=()=>serversView(S.pid,b.dataset.srv));}
  else if(S.atab==="sec"){const sn=ns.filter(n=>/security_group|iam/.test(n.type));v.innerHTML=`<div class="ag">${stat("Security groups",cnt(S.g,"aws_security_group"))}${stat("IAM resources",ns.filter(n=>/iam/.test(n.type)).length)}${stat("Errors",bad,bad?"bad":"")}${stat("Warnings",is.length-bad)}</div><div class="ac" style="margin-top:14px"><h4>Security & IAM resources</h4>${tbl(sn)}</div><div class="ac fd" style="margin-top:14px"><h4>Findings</h4>${is.length?"":"No findings."}</div>`;feed(v.querySelector(".fd"),is)}
  else{v.innerHTML=`<div class="ag"><div class="ac w2"><h4>Infrastructure health · ${S.g.project?.name||""}</h4><div class="n">${ok}%</div><div style="color:var(--dim);font-size:12px;margin-bottom:10px">of resources pass validation</div>${Object.entries(byType).sort((a,b)=>b[1]-a[1]).slice(0,6).map(([k,c])=>`<div style="font-size:12px">${k} · ${c}</div><div class="hb"><i style="width:${c/mx*100}%"></i></div>`).join("")||'<div style="color:var(--dim)">No resources yet.</div>'}</div>
  <div class="ac w2"><div class="ag" style="grid-template-columns:1fr 1fr">${stat("EC2 instances",cnt(S.g,"aws_instance"))}${stat("S3 buckets",cnt(S.g,"aws_s3_bucket"))}${stat("Resources",ns.length)}${stat("Critical issues",bad,bad?"bad":"")}</div></div>
  <div class="ac w2"><h4>Region health</h4><div class="mx"><div class="${bad?"bad":is.length?"wn":"ok"}"><b>${reg}</b><br>${bad?"Errors in diagram":is.length?"Warnings":"All valid"}</div></div></div>
  <div class="ac w2 fd"><h4>Findings</h4>${is.length?"":"No findings."}</div>
  <div class="ac w4"><h4>Resource inventory</h4>${tbl(ns.slice(0,8))}</div></div>`;feed(v.querySelector(".fd"),is)}
}
function feed(box,is){is.slice(0,8).forEach(i=>box.append(el("button",{onclick:()=>{S.sel=i.node;S.tab="inspect";setTab("arch");render()}},(i.sev==="error"?"● ":"○ ")+i.msg)))}
const r0=render;render=function(){r0();renderAws()};
const o1=openProject;openProject=async function(pid){await o1(pid);S.needFit=true;setTab("ov")};
boot=async()=>{const st=await api("GET","/state");S.version=st.version;S.templates=st.templates;S.env=st.env;S.projects=st.projects;for(const s of st.providers)S.schemas[s.name]=s;useProvider("aws");fillProjects();goHome()};

/* ---- project picker (hub) ---- */
hub=async function(){
  show("hub");S.hubProv="aws";await loadData();const s=S.schemas.aws;
  const mk=async(t,name)=>{try{let id;for(const nm of (name||"my-infra").split(",").map(x=>x.trim()).filter(Boolean))id=(await api("POST","/projects",{name:nm,template:t,provider:"aws"})).graph.project.id;await refreshProjects();if(id)await openProject(id)}catch(x){fail(x)}};
  const name=el("input",{placeholder:"Project name, e.g. my-infra",value:"my-infra","aria-label":"Project name"});
  const cards=S.projects.filter(isAws).map((p,i)=>{const d=S.pd[p.id],e=d?.an?.errors||0,w=(d?.an?.issues?.length||0)-e;
    return el("div",{class:"cd pc",style:`--i:${i};--c:#FF9900`},el("h3",{},p.name||p.id),el("div",{class:"mut"},d?d.g.nodes.length+" resources":"–"),
      el("span",{class:"st "+(e?"bad":w>0?"wn":"ok"),style:"display:inline-block;margin:10px 0"},e?e+" errors":w>0?w+" warnings":"Clean"),
      el("div",{class:"row2"},el("button",{class:"go",onclick:()=>openProject(p.id).catch(fail)},"Open"),
        el("button",{class:"del",onclick:async()=>{if(!confirm(`Delete project "${p.name||p.id}"? Local files are removed; real AWS resources are not touched.`))return;try{await api("DELETE","/project/"+p.id);await refreshProjects();hub()}catch(x){fail(x)}}},"Delete")))});
  $("#hubin").replaceChildren(
    el("div",{class:"top"},el("button",{class:"ib2",onclick:()=>goHome()},"← Home"),el("span",{class:"crumb"},"Home / ",el("b",{},"AWS")),el("span",{style:"flex:1"}),tsw()),
    el("div",{class:"hh"},el("img",{src:"/static/icons/aws/aws_cloud.svg",alt:""}),el("div",{},el("h1",{},"AWS projects"),el("div",{class:"sub"},"Open a project to keep working, or start a new one from a template."))),
    el("div",{class:"sec2"},"Start a new project"),
    el("div",{class:"cd newp",style:"--c:#FF9900"},el("label",{class:"mut"},"Project name (separate several with commas)"),name,
      el("div",{class:"tpls"},...S.templates.filter(t=>t.provider==="*"||t.provider==="aws").map(t=>el("button",{class:"tp",onclick:()=>mk(t.id,name.value)},el("b",{},t.name),el("span",{},t.blurb))),
      el("button",{class:"tp",id:"hubimp",onclick:()=>importDialog("aws")},el("b",{},"⤒ Import project…"),el("span",{},"From a diagram file (.orca.json), a zip export or Terraform (.tf). You can also drop a file on this page.")))),
    el("div",{class:"sec2"},"Your projects"),
    cards.length?el("div",{class:"pgrid2"},...cards):el("div",{class:"mut"},"No projects yet. Pick a template above."));
};
newProjectDialog=()=>hub();
$("#newp").onclick=()=>hub();

/* ---- Security group settings: click a group on Resources or Security & IAM ---- */
const escH=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function sgPanel(id){
  const n=S.g&&S.g.nodes.find(x=>x.id===id);if(!n)return;
  closeSg();
  const nm=i=>{const o=S.g.nodes.find(x=>x.id===i);return o?o.name:"(removed)"};
  const a=n.attrs||{};
  const vpcE=S.g.edges.find(e=>e.to===n.id&&e.port==="vpc"),vpc=vpcE?nm(vpcE.from):"–";
  const ing=a.ingress||[],eg=a.egress||defaultOf(n,"egress")||[];
  const proto=r=>{const p=r.protocol||"tcp";return p==="-1"?"All":p.toUpperCase()};
  const ports=r=>(r.protocol||"tcp")==="-1"?"All":r.protocol==="icmp"?"ICMP":Number(r.from_port)===Number(r.to_port)?String(r.from_port??"–"):`${r.from_port??"–"}–${r.to_port??"–"}`;
  const src=r=>r.sg?`Group <b>${escH(nm(r.sg))}</b>`:escH(r.cidr||"–");
  const wide=(r,out)=>!out&&!r.sg&&/^(0\.0\.0\.0\/0|::\/0)$/.test(r.cidr||"")&&![80,443].includes(Number(r.from_port))||false;
  const rules=(rs,out)=>rs.length?`<table class="t"><tr><th>Description</th><th>Protocol</th><th>Port</th><th>${out?"Destination":"Source"}</th></tr>${rs.map(r=>`<tr><td>${escH(r.description||"–")}</td><td>${proto(r)}</td><td class="mono">${ports(r)}</td><td class="mono">${src(r)}${wide(r,out)?' <span class="st wn">open to the internet</span>':""}</td></tr>`).join("")}</table>`:`<div class="mut">${out?"No outbound rules: all outbound traffic is blocked.":"No inbound rules: nothing can reach resources in this group."}</div>`;
  const users=S.g.edges.filter(e=>e.from===n.id&&e.port==="security_groups").map(e=>S.g.nodes.find(x=>x.id===e.to)).filter(Boolean);
  const issues=(S.an?.issues||[]).filter(i=>i.node===n.id);
  const tags=Object.entries(a.tags||{});
  const sev=sevOf(S.an,n.id);
  const kv=(k,v)=>`<div class="kvr"><span>${k}</span><b>${v}</b></div>`;
  const box=H(`<div id="sgov"><aside class="sgd" role="dialog" aria-label="Security group settings">
    <div class="sgh"><img src="${iconUrl(iconFor(n))}" width="32" height="32" alt=""><div><h3>${escH(n.name)}</h3><div class="mut mono">aws_security_group.${escH(n.name)}</div></div><span class="st ${sev}">${LBL[sev]}</span><button class="x" id="sgx" title="Close">×</button></div>
    <div class="sgb">
      <h4>Settings</h4>
      ${kv("Group name",escH(a.name||defaultOf(n,"name")||"–"))}${kv("Description",escH(a.description||"–"))}${kv("VPC",escH(vpc))}${kv("Region",escH(S.g.settings.region||"–"))}
      <h4>Inbound rules <small>${ing.length}</small></h4>${rules(ing,false)}
      <h4>Outbound rules <small>${eg.length}</small></h4>${rules(eg,true)}
      <h4>Attached to <small>${users.length}</small></h4>
      ${users.length?users.map(u=>`<div class="kvr"><span>${escH(lbl(u))}</span><b>${escH(u.name)}${u.type==="aws_instance"?` <button class="lnk" data-srv2="${escH(u.name)}">Server ›</button>`:""}</b></div>`).join(""):'<div class="mut">Not attached to anything yet. Drag its blue dot onto an EC2 instance or load balancer on the Architecture tab.</div>'}
      ${tags.length?`<h4>Tags</h4>${tags.map(([k,v])=>kv(escH(k),escH(v))).join("")}`:""}
      ${issues.length?`<h4>Issues</h4>${issues.map(i=>`<div class="issue ${i.sev}">${escH(i.msg)}</div>`).join("")}`:""}
    </div>
    <div class="sgf"><button class="primary" id="sged">Edit in diagram</button><button id="sgc">Close</button></div></aside></div>`);
  box.onclick=e=>{if(e.target===box)closeSg()};
  box.querySelector("#sgx").onclick=box.querySelector("#sgc").onclick=closeSg;
  box.querySelector("#sged").onclick=()=>{closeSg();S.sel=n.id;S.tab="inspect";setTab("arch");render()};
  box.querySelectorAll("[data-srv2]").forEach(b=>b.onclick=()=>{closeSg();serversView(S.pid,b.dataset.srv2)});
  document.body.append(box);box.querySelector("#sgx").focus();
}
function closeSg(){document.getElementById("sgov")?.remove()}
addEventListener("keydown",e=>{if(e.key==="Escape")closeSg()});
