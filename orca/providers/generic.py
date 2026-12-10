"""Schema-driven providers (Azure, GCP, Docker, Kubernetes).

Same idea as AWS: a data schema describes each resource, and this module turns a graph into
Terraform and back. Fidelity rule for parsing: a resource is only mapped to a visual node when
regenerating it from the extracted settings reproduces the original text exactly. Anything else
is kept verbatim as a raw node, so reading code never silently drops or rewrites it.
"""
import hashlib
import re

from .. import hcl
from ..hcl import literal, quote
from ..model import Ctx, topo_order
from . import aws


def norm(s):
    return re.sub(r"\s+", "", s)


class Tree:
    """Nested HCL body: attribute lines plus child blocks addressed by dotted path."""

    def __init__(self, merge=True):
        self.lines, self.kids, self.merge = [], [], merge

    def at(self, path):
        t = self
        for part in [p for p in (path or "").split(".") if p]:
            nxt = next((k for n, k in t.kids if n == part and k.merge), None)
            if nxt is None:
                nxt = Tree()
                t.kids.append((part, nxt))
            t = nxt
        return t

    def add(self, path, line):
        self.at(path).lines.append(line)

    def rep(self, path, name, lines):
        k = Tree(merge=False)
        k.lines = list(lines)
        self.at(path).kids.append((name, k))

    def render(self):
        body = list(self.lines)
        for name, k in self.kids:
            sub = aws.wrap(name, k.render())
            body += ([""] + sub) if body else sub
        return body


def render_value(a, v):
    k = a["kind"]
    if k == "int":
        return str(int(v))
    if k == "bool":
        return "true" if v else "false"
    if k in ("list", "map", "multiselect"):
        return literal(v)
    return quote(str(v))


# ---- hooks for resources whose layout is not flat -----------------------------------------

def _block_at(block, path):
    cur = block
    for part in [p for p in (path or "").split(".") if p]:
        kids = cur.blocks_of(part)
        if not kids:
            return None
        cur = kids[0]
    return cur


def _lit(block, key):
    if block is None or key not in block.attrs:
        return None
    k, v = hcl.evaluate(block.attrs[key].raw)
    return v if k == "lit" else None


def g_vm(node, ctx, T):
    a = node["attrs"]
    if a.get("ssh_public_key"):
        T.rep("", "admin_ssh_key", [f"username = {quote(a.get('admin_username') or 'azureuser')}",
                                    f"public_key = {quote(a['ssh_public_key'])}"])


def p_vm(node, block):
    k = _block_at(block, "admin_ssh_key")
    if k is not None and _lit(k, "public_key"):
        node["attrs"]["ssh_public_key"] = _lit(k, "public_key")


def g_deploy(node, ctx, T):
    a = node["attrs"]
    app = a.get("app") or node["name"]
    T.add("spec", f"replicas = {int(a.get('replicas', 1))}")
    T.add("spec.selector", f"match_labels = {literal({'app': app})}")
    T.add("spec.template.metadata", f"labels = {literal({'app': app})}")
    T.add("spec.template.spec.container", f"name = {quote(app)}")
    if a.get("image"):
        T.add("spec.template.spec.container", f"image = {quote(a['image'])}")
    if a.get("container_port"):
        T.rep("spec.template.spec.container", "port", [f"container_port = {int(a['container_port'])}"])


def p_deploy(node, block):
    a = node["attrs"]
    sp = _block_at(block, "spec")
    sel = _block_at(block, "spec.selector")
    if sel is not None and "match_labels" in sel.attrs:
        k, v = hcl.evaluate(sel.attrs["match_labels"].raw)
        if k == "lit" and isinstance(v, dict) and "app" in v:
            a["app"] = v["app"]
    if _lit(sp, "replicas") is not None:
        a["replicas"] = _lit(sp, "replicas")
    c = _block_at(block, "spec.template.spec.container")
    if c is not None:
        if _lit(c, "image"):
            a["image"] = _lit(c, "image")
        pb = c.blocks_of("port")
        if pb and _lit(pb[0], "container_port") is not None:
            a["container_port"] = _lit(pb[0], "container_port")


def g_svc(node, ctx, T):
    a = node["attrs"]
    T.add("spec", f"selector = {literal({'app': a.get('app') or node['name']})}")
    if a.get("type"):
        T.add("spec", f"type = {quote(a['type'])}")
    T.rep("spec", "port", [f"port = {int(a.get('port', 80))}", f"target_port = {int(a.get('target_port', 80))}"])


def p_svc(node, block):
    a = node["attrs"]
    sp = _block_at(block, "spec")
    if sp is not None and "selector" in sp.attrs:
        k, v = hcl.evaluate(sp.attrs["selector"].raw)
        if k == "lit" and isinstance(v, dict) and "app" in v:
            a["app"] = v["app"]
    if _lit(sp, "type"):
        a["type"] = _lit(sp, "type")
    pb = sp.blocks_of("port") if sp is not None else []
    if pb:
        for src, dst in (("port", "port"), ("target_port", "target_port")):
            if _lit(pb[0], src) is not None:
                a[dst] = _lit(pb[0], src)


GEN_HOOKS = {"azurerm_linux_virtual_machine": g_vm, "kubernetes_deployment_v1": g_deploy, "kubernetes_service_v1": g_svc}
PARSE_HOOKS = {"azurerm_linux_virtual_machine": p_vm, "kubernetes_deployment_v1": p_deploy, "kubernetes_service_v1": p_svc}


class GenericProvider:
    def __init__(self, name, label, icon, types, categories, regions, header, settings_fields=(), region_attr="region",
                 defaults=None):
        self.name, self.label, self.icon = name, label, icon
        self.types = {t["tf"]: t for t in types}
        self.types["raw"] = aws.S.RAW_TYPE
        self._types, self.categories, self.regions = types, categories, regions
        self.header_fn, self.settings_fields, self.region_attr = header, list(settings_fields), region_attr
        self.defaults = defaults or {}

    def schema(self):
        return {"name": self.name, "label": self.label, "icon": self.icon, "regions": self.regions,
                "categories": self.categories, "types": self._types, "raw": aws.S.RAW_TYPE,
                "settings_fields": self.settings_fields, "defaults": self.defaults, "policies": []}

    # ------------------------------------------------------------------ generate
    def gen_node(self, node, ctx):
        spec = ctx.spec(node)
        tf = node["type"]
        if tf == "raw":
            return [{"owner": node["id"], "addr": f"{node['attrs'].get('tf', 'raw')}.{node['name']}",
                     "text": node["attrs"].get("text", "")}]
        attrs = node["attrs"]
        T = Tree()
        for a in spec["attrs"]:
            key, kind = a["key"], a["kind"]
            if a.get("virtual"):
                continue
            path = a.get("path", "")
            out_key = a.get("tf_key", key)
            if kind == "const":
                T.add(path, f"{out_key} = {literal(a['value'])}")
                continue
            v = attrs.get(key)
            if kind == "flag":
                if v:
                    T.rep(path, a["block_name"], [])
                continue
            if v is None or v == "" or v == [] or v == {}:
                continue
            if kind == "blocks":
                for row in v:
                    lines = [f"{f} = {literal(row[f])}" for f in a["fields"] if row.get(f) not in (None, "", [])]
                    T.rep(path, a["block_name"], lines)
                continue
            T.add(path, f"{out_key} = {render_value(a, v)}")
        for p in spec["ports"]:
            srcs = ctx.src(node, p["key"])
            if not srcs:
                continue
            if p.get("kind", "attr") == "attr":
                refs = [ctx.ref(s, p["output"]) for s in srcs]
                T.add(p.get("path", ""), f"{p['tf_attr']} = " + ("[" + ", ".join(refs) + "]" if p["multi"] else refs[0]))
                for al in p.get("also", []):
                    T.add(p.get("path", ""), f"{al['tf_attr']} = {ctx.ref(srcs[0], al['output'])}")
            else:
                nb = p["nested"]
                for s in srcs:
                    lines = [f"{k} = {literal(v)}" for k, v in nb.get("extra", {}).items()]
                    lines.append(f"{nb['attr']} = {ctx.ref(s, p['output'])}")
                    T.rep(p.get("path", ""), nb["block"], lines)
        if tf in GEN_HOOKS:
            GEN_HOOKS[tf](node, ctx, T)
        text = "\n".join(hcl.align(aws.wrap(f'resource "{tf}" "{node["name"]}"', T.render())))
        return [{"owner": node["id"], "addr": f"{tf}.{node['name']}", "text": text}]

    def generate(self, graph):
        ctx = Ctx(graph, self.types)
        blocks = []
        for n in topo_order(graph, ctx):
            blocks += self.gen_node(n, ctx)
        parts = self.header_fn(graph["settings"]) + [b["text"] for b in blocks] + [b["text"] for b in graph["raw_blocks"]]
        text = "\n\n".join(p for p in parts if p.strip()) + "\n"
        per_node, addr_map = {}, {}
        for b in blocks:
            per_node.setdefault(b["owner"], []).append(b["text"])
            addr_map[b["addr"]] = b["owner"]
        for b in graph["raw_blocks"]:
            if b.get("owner"):
                per_node.setdefault(b["owner"], []).append(b["text"])
        return {"hcl": text, "hash": hashlib.sha1(text.encode()).hexdigest()[:12],
                "blocks": {k: "\n\n".join(v) for k, v in per_node.items()}, "addr_map": addr_map}

    def validate(self, graph):
        return aws.validate(graph, self.types)

    # ------------------------------------------------------------------ parse
    def _conv(self, a, raw):
        k, v = hcl.evaluate(raw)
        if k != "lit":
            return None
        kind = a["kind"]
        if kind in ("str", "select", "cidr", "text"):
            return v if isinstance(v, str) else None
        if kind == "int":
            return v if isinstance(v, int) and not isinstance(v, bool) else None
        if kind == "bool":
            return v if isinstance(v, bool) else None
        if kind in ("list", "multiselect"):
            return v if isinstance(v, list) else None
        if kind == "map":
            return v if isinstance(v, dict) else None
        return None

    def _ref(self, raw):
        k, v = hcl.evaluate(raw)
        if k == "ref":
            return [v]
        if k == "refs":
            return list(v)
        m = re.match(r"^([a-z][a-z0-9_]*)\.([A-Za-z_][\w\-]*)\.(.+)$", raw.strip())
        return [(m.group(1), m.group(2), m.group(3))] if m else None

    def parse(self, text, region=None):
        items = hcl.parse(text)
        res = aws.Res()
        res.region = region
        want = self.header_fn({"region": region, **self.defaults, **{}})
        pending = []
        for it in items:
            if not isinstance(it, hcl.Block):
                res.warnings.append(f"line {it.line}: top-level attribute '{it.key}' ignored")
                continue
            t, labels = it.type, it.labels
            if t == "resource" and len(labels) == 2:
                tf, name = labels
                if tf in self.types and tf != "raw":
                    n = {"id": aws.det_id(tf, name), "type": tf, "name": name, "attrs": {}, "extra": []}
                    res.nodes.append(n)
                    res.index[(tf, name)] = n
                    pending.append((n, it))
                else:
                    res.nodes.append({"id": aws.det_id(tf, name), "type": "raw", "name": name,
                                      "attrs": {"tf": tf, "text": it.raw}, "extra": []})
                    res.report.append({"addr": f"{tf}.{name}", "status": "raw", "detail": "no visual model yet; kept verbatim"})
            elif t in ("terraform", "provider"):
                # settings are read from the provider block when it is the simple generated shape
                if t == "provider" and labels and labels[0] == self.name:
                    for fld in [self.region_attr] + [f["key"] for f in self.settings_fields]:
                        if fld in it.attrs:
                            val = hcl.unquote(it.attrs[fld].raw)
                            if val:
                                res.settings["region" if fld == self.region_attr else fld] = val
                                if fld == self.region_attr:
                                    res.region = val
                gen_blocks = [b for b in self.header_fn({**self.defaults, **res.settings, "region": res.region or region})
                              if b.startswith(t)]
                if any(norm(g) == norm(it.raw) for g in gen_blocks):
                    res.report.append({"addr": ".".join([t] + labels), "status": "mapped", "detail": "regenerated"})
                else:
                    res.settings[f"{t}_raw"] = True
                    res.raw.append({"kind": t, "text": it.raw})
                    res.report.append({"addr": ".".join([t] + labels), "status": "raw", "detail": "custom settings kept verbatim"})
            else:
                res.raw.append({"kind": t, "text": it.raw})
                res.report.append({"addr": ".".join([t] + labels), "status": "raw", "detail": f"{t} blocks are opaque in this version"})

        blocks = {}
        for n, b in pending:
            blocks[n["id"]] = b
            self._fill(n, b, res)

        # fidelity check: unmapped variants fall back to raw (kept verbatim), repeat until stable
        for _ in range(6):
            tmp = {"nodes": [n for n in res.nodes], "edges": res.edges, "settings": {}, "raw_blocks": []}
            ctx = Ctx(tmp, self.types)
            bad = [n for n in res.nodes if n["id"] in blocks and norm(self.gen_node(n, ctx)[0]["text"]) != norm(blocks[n["id"]].raw)]
            if not bad:
                break
            for n in bad:
                b = blocks[n["id"]]
                n["attrs"] = {"tf": n["type"], "text": b.raw}
                n["type"] = "raw"
                res.index.pop((b.labels[0], b.labels[1]), None)
                res.edges = [e for e in res.edges if n["id"] not in (e["from"], e["to"])]
                res.report.append({"addr": ".".join(b.labels), "status": "raw",
                                   "detail": "uses settings the visual model cannot express yet; kept verbatim"})
        mapped = {r["addr"] for r in res.report}
        for n, b in pending:
            addr = f"{b.labels[0]}.{b.labels[1]}"
            if addr not in mapped:
                res.report.append({"addr": addr, "status": "mapped"})
        return res

    def _fill(self, node, block, res):
        spec = self.types[node["type"]]
        for a in spec["attrs"]:
            if a.get("virtual") and a["key"] not in ("app",) and node["type"] not in PARSE_HOOKS:
                continue
            if a["kind"] == "const" or a.get("virtual"):
                continue
            blk = _block_at(block, a.get("path", ""))
            if blk is None:
                continue
            key = a.get("tf_key", a["key"])
            if a["kind"] == "flag":
                if blk.blocks_of(a["block_name"]):
                    node["attrs"][a["key"]] = True
            elif a["kind"] == "blocks":
                rows = []
                for sb in blk.blocks_of(a["block_name"]):
                    row = {}
                    for f in a["fields"]:
                        if f in sb.attrs:
                            k, v = hcl.evaluate(sb.attrs[f].raw)
                            if k == "lit":
                                row[f] = v
                    rows.append(row)
                if rows:
                    node["attrs"][a["key"]] = rows
            elif key in blk.attrs:
                v = self._conv(a, blk.attrs[key].raw)
                if v is not None:
                    node["attrs"][a["key"]] = v
        PARSE_HOOKS.get(node["type"], lambda *x: None)(node, block)
        for p in spec["ports"]:
            blk = _block_at(block, p.get("path", ""))
            if blk is None:
                continue
            if p.get("kind", "attr") == "attr":
                if p["tf_attr"] in blk.attrs:
                    for r in self._ref(blk.attrs[p["tf_attr"]].raw) or []:
                        t = res.index.get((r[0], r[1]))
                        if t and t["type"] in p["target"] and r[2] == p["output"]:
                            res.edge(t, node, p["key"])
            else:
                nb = p["nested"]
                for sb in blk.blocks_of(nb["block"]):
                    if nb["attr"] in sb.attrs:
                        for r in self._ref(sb.attrs[nb["attr"]].raw) or []:
                            t = res.index.get((r[0], r[1]))
                            if t and t["type"] in p["target"] and r[2] == p["output"]:
                                res.edge(t, node, p["key"])
