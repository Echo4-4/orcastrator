"""AWS provider: graph -> Terraform, Terraform -> graph, validation."""
import hashlib
import ipaddress
import re
import textwrap

from .. import hcl
from ..hcl import quote, literal
from ..model import Ctx, NAME_RE, find_cycle, topo_order
from . import aws_schema as S

TYPES = S.BY_TF
POLICY_ARNS = S.MANAGED_POLICIES


# ======================================================================
# helpers
# ======================================================================

def hyphen(name):
    return name.replace("_", "-")


def keypair_name(project_id, node_name):
    """AWS name (and local file name) of the key pair Orcastrator makes for an instance."""
    return f"{project_id}-{hyphen(node_name)}"


def snake(s):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def az_full(v, region):
    return region + v if isinstance(v, str) and len(v) == 1 else v


def az_store(v, region):
    if isinstance(v, str) and v.startswith(region) and len(v) == len(region) + 1:
        return v[-1]
    return v


def indent(lines, n=2):
    return [(" " * n + l) if l else l for l in lines]


def wrap(head, lines):
    return [head + " {"] + indent(lines) + ["}"]


def verbatim_lines(text):
    """Lines of an attribute or block kept verbatim, re-indented so `wrap` puts them at the resource's body level.
    The parser keeps the source's indentation on every line after the first; the closing line shows how deep it was."""
    lines = str(text).rstrip().splitlines()
    if len(lines) < 2:
        return lines
    last = lines[-1]
    depth = len(last) - len(last.lstrip()) if last.strip() in ("}", "]", ")", "})", "EOT", "EOF") or last.strip().isupper() else \
        min((len(l) - len(l.lstrip()) for l in lines[1:] if l.strip()), default=0)
    return [lines[0]] + [l[depth:] if l[:depth].strip() == "" else l.lstrip() for l in lines[1:]]


def det_id(tf, name):
    return "n_" + hashlib.sha1(f"{tf}.{name}".encode()).hexdigest()[:8]


def norm(s):
    return re.sub(r"\s+", "", s)


def assume_policy(service):
    return [
        "assume_role_policy = jsonencode({",
        '  Version = "2012-10-17"',
        "  Statement = [{",
        '    Effect    = "Allow"',
        '    Action    = "sts:AssumeRole"',
        f'    Principal = {{ Service = {quote(service)} }}',
        "  }]",
        "})",
    ]


class W:
    """Collects the pieces of one resource body."""

    def __init__(self):
        self.attrs, self.blocks, self.tail, self.comps = [], [], [], []

    def attr(self, key, expr):
        self.attrs.append(f"{key} = {expr}")

    def attr_lines(self, lines):
        self.attrs.extend(lines)

    def block(self, name, lines):
        self.blocks.append(wrap(name, lines))

    def comp(self, tf, name, attrs, blocks=()):
        self.comps.append({"type": tf, "name": name, "attrs": attrs, "blocks": list(blocks)})

    def render(self, head):
        body = list(self.attrs)
        for b in self.blocks:
            body += [""] + b if body else b
        if self.tail:
            body += [""] + self.tail if body else self.tail
        return "\n".join(hcl.align(wrap(head, body)))


# ======================================================================
# generation
# ======================================================================

def render_attr(a, v, region):
    k = a["kind"]
    if k == "int":
        return str(int(v))
    if k == "bool":
        return "true" if v else "false"
    if k in ("list", "multiselect"):
        return literal(list(v))
    if k == "az":
        return quote(az_full(v, region))
    return quote(str(v))


def rule_lines(r, ctx):
    lines = []
    if r.get("description"):
        lines.append(f"description = {quote(r['description'])}")
    lines += [f"from_port = {int(r.get('from_port', 0))}", f"to_port = {int(r.get('to_port', 0))}",
              f"protocol = {quote(str(r.get('protocol', 'tcp')))}"]
    if r.get("sg") and r["sg"] in ctx.nodes:
        lines.append(f"security_groups = [{ctx.ref(ctx.nodes[r['sg']])}]")
    elif r.get("cidr"):
        lines.append(f"cidr_blocks = [{quote(r['cidr'])}]")
    return lines


def gen_node(node, ctx):
    spec = ctx.spec(node)
    tf = node["type"]
    if tf == "raw":
        return [{"owner": node["id"], "addr": f"{node['attrs'].get('tf', 'raw')}.{node['name']}",
                 "text": node["attrs"].get("text", "")}]
    attrs = node["attrs"]
    extra = node.get("extra", [])
    xk = {e["key"] for e in extra if e["kind"] == "attr"}
    xb = {e["key"] for e in extra if e["kind"] == "block"}
    region = ctx.region
    w = W()

    for a in spec["attrs"]:
        key, kind = a["key"], a["kind"]
        if a.get("virtual") or key in xk or kind in ("tags", "rules"):
            continue
        if kind == "const":
            w.attr(key, literal(a["value"]))
            continue
        v = attrs.get(key)
        if v is None or v == "" or (kind in ("list", "multiselect") and not v):
            continue
        if kind == "text":
            w.attr_lines([f"{key} = <<-EOT"] + [("  " + l) if l else l for l in str(v).splitlines()] + ["EOT"])
        else:
            w.attr(key, render_attr(a, v, region))

    for p in spec["ports"]:
        srcs = ctx.src(node, p["key"])
        if p["kind"] == "attr" and srcs and p["tf_attr"] not in xk:
            refs = [ctx.ref(s, p["output"]) for s in srcs]
            w.attr(p["tf_attr"], "[" + ", ".join(refs) + "]" if p["multi"] else refs[0])
        elif p["kind"] == "nested":
            nb = p["nested"]
            if nb["block"] in xb and p["key"] not in ("igw", "nat"):
                pass
            for s in srcs:
                lines = [f"{k} = {literal(v)}" for k, v in nb["extra"].items()]
                lines.append(f"{nb['attr']} = {ctx.ref(s, p['output'])}")
                w.block(nb["block"], lines)
        elif p["kind"] == "assoc":
            a = p["assoc"]
            for s in srcs:
                lines = [f"{a['self_attr']} = {ctx.ref(node, a.get('self_output', 'id'))}",
                         f"{a['other_attr']} = {ctx.ref(s, a.get('other_output', 'id'))}"]
                lines += [f"{k} = {literal(v)}" for k, v in a.get("extra", {}).items()]
                w.comp(a["type"], f"{node['name']}_{s['name']}", lines)

    HOOKS.get(tf, lambda *a: None)(node, ctx, w, xk, xb)

    # Settings Orcastrator has no field for (read from imported code, or added by a template) are written back verbatim.
    for e in extra:
        if e.get("kind") == "attr":
            w.attr_lines(verbatim_lines(e["text"]))
        elif e.get("kind") == "block":
            w.blocks.append(verbatim_lines(e["text"]))

    if spec.get("tags") and "tags" not in xk:
        tags = dict(attrs.get("tags") or {})
        name_tag = tags.pop("Name", hyphen(node["name"]))
        ordered = {"Name": name_tag, **tags}
        w.attr_lines(["tags = {"] + [f"  {k if hcl.IDENT.fullmatch(k) else quote(k)} = {quote(str(v))}" for k, v in ordered.items()] + ["}"])

    out = [{"owner": node["id"], "addr": f"{tf}.{node['name']}", "text": w.render(f'resource "{tf}" "{node["name"]}"')}]
    for c in w.comps:
        cw = W()
        cw.attrs = c["attrs"]
        cw.blocks = c["blocks"]
        out.append({"owner": node["id"], "addr": f"{c['type']}.{c['name']}",
                    "text": cw.render(f'resource "{c["type"]}" "{c["name"]}"')})
    return out


# ---- per-type hooks (companions and fixed nested blocks) --------------

def h_sg(node, ctx, w, xk, xb):
    for kind in ("ingress", "egress"):
        for r in node["attrs"].get(kind) or []:
            w.block(kind, rule_lines(r, ctx))


DOCKER_MARK = "# orcastrator:install-docker"
DOCKER_USER_DATA = """#!/bin/bash
""" + DOCKER_MARK + """
set -eux
if command -v dnf >/dev/null 2>&1; then dnf install -y docker
elif command -v apt-get >/dev/null 2>&1; then apt-get update -y && apt-get install -y docker.io
elif command -v yum >/dev/null 2>&1; then yum install -y docker
fi
systemctl enable --now docker
for u in ec2-user ubuntu admin; do id "$u" >/dev/null 2>&1 && usermod -aG docker "$u" || true; done"""


def h_instance(node, ctx, w, xk, xb):
    a = node["attrs"]
    if a.get("new_key") and a.get("public_key") and not a.get("key_name") and "key_name" not in xk:
        w.comp("aws_key_pair", node["name"], [f"key_name = {quote(keypair_name(ctx.g['project']['id'], node['name']))}",
                                              f"public_key = {quote(' '.join(str(a['public_key']).split()))}"])
        w.attr("key_name", f"aws_key_pair.{node['name']}.key_name")
    if a.get("install_docker") and not a.get("user_data") and "user_data" not in xk:
        w.attr_lines(["user_data = <<-EOT"] + [("  " + l) if l else l for l in DOCKER_USER_DATA.splitlines()] + ["EOT"])
    if "ami" not in xk:
        if a.get("ami_mode", "latest_al2023") == "latest_al2023":
            w.attrs.insert(0, f"ami = data.aws_ami.{S.AMI_DATA_NAME}.id")
            ctx.flags.add("ami")
        elif a.get("ami"):
            w.attrs.insert(0, f"ami = {quote(a['ami'])}")
    if a.get("root_volume_size") and "root_block_device" not in xb:
        w.block("root_block_device", [f"volume_size = {int(a['root_volume_size'])}", "encrypted = true"])
    if a.get("imdsv2") and "metadata_options" not in xb:
        w.block("metadata_options", ['http_tokens = "required"'])
    role = ctx.one(node, "iam_role")
    if role and "iam_instance_profile" not in xk:
        w.attr("iam_instance_profile", f"aws_iam_instance_profile.{node['name']}.name")
        w.comp("aws_iam_instance_profile", node["name"],
               [f"name = {quote(hyphen(node['name']) + '-profile')}", f"role = {ctx.ref(role, 'name')}"])


def h_nat(node, ctx, w, xk, xb):
    vpc = ctx.vpc_of(node)
    if not vpc or "depends_on" in xk:
        return
    igws = [n for n in ctx.g["nodes"] if n["type"] == "aws_internet_gateway" and ctx.one(n, "vpc") is vpc]
    if igws:
        w.tail.append("depends_on = [" + ", ".join(f"aws_internet_gateway.{i['name']}" for i in igws) + "]")


def h_ebs(node, ctx, w, xk, xb):
    inst = ctx.one(node, "instance")
    if inst and not node["attrs"].get("availability_zone") and "availability_zone" not in xk:
        w.attr("availability_zone", ctx.ref(inst, "availability_zone"))


def h_db(node, ctx, w, xk, xb):
    subs = ctx.src(node, "subnets")
    if subs and "db_subnet_group_name" not in xk:
        w.attr("db_subnet_group_name", f"aws_db_subnet_group.{node['name']}.name")
        w.comp("aws_db_subnet_group", node["name"],
               [f"name = {quote(hyphen(node['name']) + '-subnets')}",
                "subnet_ids = [" + ", ".join(ctx.ref(s) for s in subs) + "]"])


def h_s3(node, ctx, w, xk, xb):
    a = node["attrs"]
    if a.get("block_public_access"):
        w.comp("aws_s3_bucket_public_access_block", node["name"],
               [f"bucket = {ctx.ref(node)}"] + [f"{k} = true" for k in
                ("block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets")])
    if a.get("versioning"):
        w.comp("aws_s3_bucket_versioning", node["name"], [f"bucket = {ctx.ref(node)}"],
               [wrap("versioning_configuration", ['status = "Enabled"'])])


def h_role(node, ctx, w, xk, xb):
    a = node["attrs"]
    if "assume_role_policy" not in xk:
        w.attr_lines(assume_policy(a.get("service", "ec2.amazonaws.com")))
    for pol in a.get("managed_policies") or []:
        w.comp("aws_iam_role_policy_attachment", f"{node['name']}_{snake(pol.rsplit('/', 1)[-1])}",
               [f"role = {ctx.ref(node, 'name')}", f"policy_arn = {quote(POLICY_ARNS.get(pol, pol))}"])


HOOKS = {
    "aws_security_group": h_sg, "aws_instance": h_instance, "aws_nat_gateway": h_nat,
    "aws_ebs_volume": h_ebs, "aws_db_instance": h_db, "aws_s3_bucket": h_s3, "aws_iam_role": h_role,
}


def header_blocks(graph):
    st = graph["settings"]
    out = []
    if not st.get("terraform_raw"):
        be = st.get("backend") or {}
        if be.get("type") == "s3" and be.get("bucket"):
            from .. import remote_state                 # S3 native locking (use_lockfile) needs 1.10+
            back = "\n\n" + "\n".join("  " + l for l in remote_state.backend_lines(be, st.get("_state_key")))
            need = "1.10"
        else:
            back, need = "", "1.6"
        out.append(f'terraform {{\n  required_version = ">= {need}"{back}\n\n  required_providers {{\n    aws = {{\n'
                   '      source  = "hashicorp/aws"\n      version = "~> 6.0"\n    }\n  }\n}')
    if not st.get("provider_raw"):
        lines = [f"region = {quote(st.get('region', 'us-east-1'))}"]
        body = lines[:]
        if st.get("role_arn"):
            body += [""] + wrap("assume_role", [f"role_arn = {quote(st['role_arn'])}"])
        out.append("\n".join(wrap('provider "aws"', body)))
    return out


def generate(graph):
    ctx = Ctx(graph, TYPES)
    ctx.region = graph["settings"].get("region", "us-east-1")
    ctx.flags = set()
    blocks = []
    for n in topo_order(graph, ctx):
        blocks += gen_node(n, ctx)
    parts = header_blocks(graph)
    if "ami" in ctx.flags and not any(b.get("kind") == "data" for b in graph["raw_blocks"]):
        parts.append(S.AMI_DATA_BLOCK)
    parts += [b["text"] for b in blocks]
    parts += [b["text"] for b in graph["raw_blocks"]]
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


# ======================================================================
# parsing (Terraform -> graph)
# ======================================================================

class Res:
    def __init__(self):
        self.nodes, self.edges, self.raw, self.warnings = [], [], [], []
        self.index = {}
        self.settings = {}
        self.profiles, self.groups = {}, {}
        self.used_profiles, self.used_groups = set(), set()
        self.ami_ok = False
        self.comp_blocks = {}
        self.report = []

    def edge(self, src, dst, port):
        self.edges.append({"id": f"e_{src['id'][2:]}_{dst['id'][2:]}_{port}", "from": src["id"], "to": dst["id"], "port": port})


def heredoc_text(raw):
    m = re.match(r"^<<[-~]?([A-Za-z_][A-Za-z0-9_]*)\n(.*)\n\s*\1\s*$", raw.strip(), re.S)
    return textwrap.dedent(m.group(2)) if m else None


def convert(a, raw, region):
    k = a["kind"]
    if k == "text" and raw.lstrip().startswith("<<"):
        return heredoc_text(raw)
    kind, v = hcl.evaluate(raw)
    if kind != "lit":
        return None
    if k in ("str", "text", "cidr", "select"):
        return v if isinstance(v, str) else None
    if k == "az":
        return az_store(v, region) if isinstance(v, str) else None
    if k == "int":
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    if k == "bool":
        return v if isinstance(v, bool) else None
    if k in ("list", "multiselect"):
        return v if isinstance(v, list) and all(isinstance(x, str) for x in v) else None
    return None


def extra_attr(node, key, a):
    node["extra"].append({"kind": "attr", "key": key, "text": f"{key} = {a.raw}"})


def lookup(res, ref, types):  # noqa: D103
    if not ref:
        return None
    n = res.index.get((ref[0], ref[1]))
    return n if n and n["type"] in types else None


def parse_rules(blocks, res, node, region):
    rules, left = [], []
    for b in blocks:
        at = b.attrs
        ok = set(at) <= {"description", "from_port", "to_port", "protocol", "cidr_blocks", "security_groups"}
        r = {}
        try:
            if "description" in at:
                r["description"] = hcl.unquote(at["description"].raw)
                ok &= r["description"] is not None
            for f in ("from_port", "to_port"):
                k, v = hcl.evaluate(at[f].raw)
                ok &= k == "lit" and isinstance(v, int)
                r[f] = v
            k, v = hcl.evaluate(at["protocol"].raw)
            ok &= k == "lit" and isinstance(v, str)
            r["protocol"] = v
            if "cidr_blocks" in at:
                k, v = hcl.evaluate(at["cidr_blocks"].raw)
                ok &= k == "lit" and isinstance(v, list) and len(v) == 1
                r["cidr"] = v[0] if ok else None
            elif "security_groups" in at:
                k, v = hcl.evaluate(at["security_groups"].raw)
                t = lookup(res, v[0] if k == "refs" and len(v) == 1 else None, {"aws_security_group"})
                ok &= t is not None
                r["sg"] = t["id"] if t else None
            else:
                ok = False
        except KeyError:
            ok = False
        (rules if ok else left).append(r if ok else b)
    return rules, left


def p_sg(node, block, res, used, usedb):
    region = res.region
    for kind in ("ingress", "egress"):
        bs = block.blocks_of(kind)
        rules, left = parse_rules(bs, res, node, region)
        node["attrs"][kind] = rules
        usedb.update(id(b) for b in bs if not isinstance(b, type(None)) and b not in left)


def p_instance(node, block, res, used, usedb):
    at = block.attrs
    if "user_data" in at and at["user_data"].raw.lstrip().startswith("<<"):
        txt = heredoc_text(at["user_data"].raw)
        if txt is not None and txt.strip() == DOCKER_USER_DATA.strip():      # our own startup script: show it as the checkbox
            node["attrs"]["install_docker"] = True
            used.add("user_data")
    if "ami" in at:
        k, v = hcl.evaluate(at["ami"].raw)
        if k == "ref" and v == ("data.aws_ami", S.AMI_DATA_NAME, "id") and res.ami_ok:
            node["attrs"]["ami_mode"] = "latest_al2023"
            used.add("ami")
        elif k == "lit" and isinstance(v, str):
            node["attrs"].update(ami_mode="custom", ami=v)
            used.add("ami")
        else:
            node["attrs"]["ami_mode"] = "custom"
    for b in block.blocks_of("root_block_device"):
        bat = b.attrs
        k, v = hcl.evaluate(bat["volume_size"].raw) if "volume_size" in bat else ("raw", None)
        enc = hcl.evaluate(bat["encrypted"].raw) if "encrypted" in bat else None
        if k == "lit" and isinstance(v, int) and set(bat) <= {"volume_size", "encrypted"} and enc == ("lit", True):
            node["attrs"]["root_volume_size"] = v
            usedb.add(id(b))
    node["attrs"]["imdsv2"] = False
    for b in block.blocks_of("metadata_options"):
        if set(b.attrs) == {"http_tokens"} and hcl.evaluate(b.attrs["http_tokens"].raw) == ("lit", "required"):
            node["attrs"]["imdsv2"] = True
            usedb.add(id(b))
    if "iam_instance_profile" in at:
        k, v = hcl.evaluate(at["iam_instance_profile"].raw)
        if k == "ref" and v[0] == "aws_iam_instance_profile" and v[1] in res.profiles:
            role = res.profiles[v[1]]
            res.edge(role, node, "iam_role")
            res.used_profiles.add(v[1])
            used.add("iam_instance_profile")


def p_nat(node, block, res, used, usedb):
    if "depends_on" in block.attrs:
        k, v = hcl.evaluate(block.attrs["depends_on"].raw)
        if k == "refs" and all(r[0] == "aws_internet_gateway" for r in v):
            used.add("depends_on")


def p_ebs(node, block, res, used, usedb):
    if "availability_zone" in block.attrs:
        k, v = hcl.evaluate(block.attrs["availability_zone"].raw)
        if k == "ref" and v[0] == "aws_instance" and v[2] == "availability_zone":
            used.add("availability_zone")


def p_db(node, block, res, used, usedb):
    if "db_subnet_group_name" in block.attrs:
        k, v = hcl.evaluate(block.attrs["db_subnet_group_name"].raw)
        if k == "ref" and v[0] == "aws_db_subnet_group" and v[1] in res.groups:
            for s in res.groups[v[1]]:
                res.edge(s, node, "subnets")
            res.used_groups.add(v[1])
            used.add("db_subnet_group_name")


def p_role(node, block, res, used, usedb):
    if "assume_role_policy" in block.attrs:
        raw = block.attrs["assume_role_policy"].raw
        m = re.search(r'Service\s*=\s*"([^"]+)"', raw)
        if m and norm(raw) == norm("\n".join(assume_policy(m.group(1))).split("=", 1)[1]):
            node["attrs"]["service"] = m.group(1)
            used.add("assume_role_policy")
    node["attrs"].setdefault("managed_policies", [])


PARSERS = {"aws_security_group": p_sg, "aws_instance": p_instance, "aws_nat_gateway": p_nat,
           "aws_ebs_volume": p_ebs, "aws_db_instance": p_db, "aws_iam_role": p_role}


def parse_node(node, block, res):
    spec = TYPES[node["type"]]
    tf, region = node["type"], res.region
    used, usedb = set(), set()
    ports = {p["tf_attr"]: p for p in spec["ports"] if p["kind"] == "attr"}
    aspec = {a["key"]: a for a in spec["attrs"] if not a.get("virtual")}
    PARSERS.get(tf, lambda *a: None)(node, block, res, used, usedb)

    for key, a in block.attrs.items():
        if key in used:
            continue
        if key in ports:
            p = ports[key]
            k, v = hcl.evaluate(a.raw)
            refs = [v] if k == "ref" else v if k == "refs" and p["multi"] else None
            tgts = [lookup(res, r, p["target"]) for r in refs] if refs else []
            if refs and all(tgts) and all(r[2] == p["output"] for r in refs) and (p["multi"] or len(refs) == 1):
                for t in tgts:
                    res.edge(t, node, p["key"])
            else:
                extra_attr(node, key, a)
        elif key == "tags" and spec.get("tags"):
            k, v = hcl.evaluate(a.raw)
            if k == "lit" and isinstance(v, dict) and all(isinstance(x, str) for x in v.values()):
                if v.get("Name") == hyphen(node["name"]):
                    v = {kk: vv for kk, vv in v.items() if kk != "Name"}
                node["attrs"]["tags"] = v
            else:
                extra_attr(node, key, a)
        elif key in aspec and aspec[key]["kind"] == "const":
            k, v = hcl.evaluate(a.raw)
            if (k, v) != ("lit", aspec[key]["value"]):
                extra_attr(node, key, a)
        elif key in aspec and aspec[key]["kind"] not in ("rules", "tags"):
            val = convert(aspec[key], a.raw, region)
            if val is None:
                extra_attr(node, key, a)
            else:
                node["attrs"][key] = val
        else:
            extra_attr(node, key, a)

    for b in block.blocks:
        if id(b) in usedb:
            continue
        done = False
        for p in spec["ports"]:
            nb = p.get("nested")
            if p["kind"] != "nested" or nb["block"] != b.type:
                continue
            bat = b.attrs
            if nb["attr"] not in bat or set(bat) != set(nb["extra"]) | {nb["attr"]}:
                continue
            same = all(hcl.evaluate(bat[k].raw) == ("lit", v) for k, v in nb["extra"].items())
            k, v = hcl.evaluate(bat[nb["attr"]].raw)
            t = lookup(res, v if k == "ref" else None, p["target"])
            if same and t and v[2] == p["output"]:
                res.edge(t, node, p["key"])
                done = True
                break
        if not done and not (tf == "aws_security_group" and b.type in ("ingress", "egress") and id(b) in usedb):
            node["extra"].append({"kind": "block", "key": b.type, "text": b.raw})


S3_BACKEND_KEYS = {"bucket", "key", "region", "encrypt", "use_lockfile", "kms_key_id"}


def parse_s3_backend(b):
    """backend "s3" with literal bucket/key/region (and encrypt/use_lockfile/kms_key_id) -> settings.backend, else None."""
    if b.labels != ["s3"] or b.blocks or not {"bucket", "key", "region"} <= set(b.attrs) <= S3_BACKEND_KEYS:
        return None
    vals = {}
    for k, at in b.attrs.items():
        ev = hcl.evaluate(at.raw)
        if ev[0] != "lit":
            return None
        vals[k] = ev[1]
    if vals.get("encrypt") is False or vals.get("use_lockfile") is False:
        return None                       # kept verbatim: Orcastrator always writes encrypt and use_lockfile = true
    return {"type": "s3", "bucket": vals["bucket"], "key": vals["key"], "region": vals["region"],
            "kms_key_id": vals.get("kms_key_id", ""), "encrypt": True, "use_lockfile": True}


def parse(text, region="us-east-1"):
    items = hcl.parse(text)
    res = Res()
    res.region = region
    res.settings = {}
    pending = []

    for it in items:
        if not isinstance(it, hcl.Block):
            res.warnings.append(f"line {it.line}: top-level attribute '{it.key}' ignored")
            continue
        t, labels = it.type, it.labels
        if t == "resource" and len(labels) == 2:
            tf, name = labels
            if tf in S.COMPANION_TYPES:
                pending.append(it)
            elif tf in TYPES and tf != "raw":
                n = {"id": det_id(tf, name), "type": tf, "name": name, "attrs": {}, "extra": []}
                res.nodes.append(n)
                res.index[(tf, name)] = n
                res.report.append({"addr": f"{tf}.{name}", "status": "mapped", "block": it})
            else:
                n = {"id": det_id(tf, name), "type": "raw", "name": name, "attrs": {"tf": tf, "text": it.raw}, "extra": []}
                res.nodes.append(n)
                res.report.append({"addr": f"{tf}.{name}", "status": "raw", "detail": "no visual model yet; kept verbatim"})
        elif t == "terraform":
            be = [b for b in it.blocks if b.type == "backend"]
            s3 = parse_s3_backend(be[0]) if len(be) == 1 else None
            ok = set(it.attrs) <= {"required_version"} and all(b.type == "required_providers" or (b in be and s3) for b in it.blocks)
            if ok and s3:
                res.settings["backend"] = s3
                res.report.append({"addr": "terraform", "status": "mapped",
                                   "detail": "S3 backend read into the project's State settings (change it on the Delivery tab)"})
            elif ok:
                res.report.append({"addr": "terraform", "status": "mapped", "detail": "regenerated (version constraints are normalized)"})
            else:
                res.settings["terraform_raw"] = True
                res.raw.append({"kind": "terraform", "text": it.raw})
                res.report.append({"addr": "terraform", "status": "raw", "detail": "backend/other settings kept verbatim"})
        elif t == "provider" and labels == ["aws"]:
            at, bl = it.attrs, it.blocks
            ar = [b for b in bl if b.type == "assume_role" and set(b.attrs) == {"role_arn"}]
            reg = hcl.unquote(at["region"].raw) if "region" in at else None
            if set(at) == {"region"} and reg and len(bl) == len(ar) <= 1:
                res.settings["region"] = reg
                res.region = reg
                if ar:
                    res.settings["role_arn"] = hcl.unquote(ar[0].attrs["role_arn"].raw) or ""
                res.report.append({"addr": "provider.aws", "status": "mapped"})
            else:
                res.settings["provider_raw"] = True
                if reg:
                    res.settings["region"] = reg
                    res.region = reg
                res.raw.append({"kind": "provider", "text": it.raw})
                res.report.append({"addr": "provider.aws", "status": "raw", "detail": "extra provider settings kept verbatim"})
        elif t == "data" and labels == ["aws_ami", S.AMI_DATA_NAME] and norm(it.raw) == norm(S.AMI_DATA_BLOCK):
            res.ami_ok = True
            res.report.append({"addr": "data.aws_ami.al2023", "status": "mapped"})
        else:
            addr = ".".join([t] + labels)
            res.raw.append({"kind": t, "text": it.raw})
            res.report.append({"addr": addr, "status": "raw", "detail": f"{t} blocks are opaque in this version"})

    # companions that carry state other nodes need
    rest = []
    for b in pending:
        tf, name = b.labels
        at = b.attrs
        if tf == "aws_iam_instance_profile" and "role" in at:
            k, v = hcl.evaluate(at["role"].raw)
            role = lookup(res, v if k == "ref" else None, {"aws_iam_role"})
            if role and v[2] == "name":
                res.profiles[name] = role
                continue
        elif tf == "aws_db_subnet_group" and "subnet_ids" in at:
            k, v = hcl.evaluate(at["subnet_ids"].raw)
            subs = [lookup(res, r, {"aws_subnet"}) for r in v] if k == "refs" else []
            if subs and all(subs):
                res.groups[name] = subs
                continue
        rest.append(b)

    for n in list(res.nodes):
        blk = next((r["block"] for r in res.report if r.get("block") is not None and r["addr"] == f"{n['type']}.{n['name']}"), None)
        if blk is not None and n["type"] != "raw":
            parse_node(n, blk, res)

    assoc = {}
    for tf, spec in TYPES.items():
        for p in spec["ports"]:
            if p["kind"] == "assoc":
                assoc.setdefault(p["assoc"]["type"], []).append((spec, p))

    for b in rest:
        tf, name = b.labels
        at = b.attrs
        done = False
        if tf in assoc:
            for spec, p in assoc[tf]:
                a = p["assoc"]
                if a["self_attr"] in at and a["other_attr"] in at:
                    k1, v1 = hcl.evaluate(at[a["self_attr"]].raw)
                    k2, v2 = hcl.evaluate(at[a["other_attr"]].raw)
                    own = lookup(res, v1 if k1 == "ref" else None, {spec["tf"]})
                    oth = lookup(res, v2 if k2 == "ref" else None, p["target"])
                    extra_ok = set(at) <= {a["self_attr"], a["other_attr"]} | set(a.get("extra", {})) and not b.blocks
                    if own and oth and extra_ok:
                        res.edge(oth, own, p["key"])
                        done = True
                        break
        elif tf in ("aws_s3_bucket_public_access_block", "aws_s3_bucket_versioning") and "bucket" in at:
            k, v = hcl.evaluate(at["bucket"].raw)
            bk = lookup(res, v if k == "ref" else None, {"aws_s3_bucket"})
            if bk and tf.endswith("public_access_block"):
                flags = {"block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"}
                if set(at) == flags | {"bucket"} and all(hcl.evaluate(at[f].raw) == ("lit", True) for f in flags):
                    bk["attrs"]["block_public_access"] = True
                    done = True
            elif bk and tf.endswith("versioning"):
                vc = b.blocks_of("versioning_configuration")
                if set(at) == {"bucket"} and len(vc) == 1 and set(vc[0].attrs) == {"status"} \
                        and hcl.evaluate(vc[0].attrs["status"].raw) == ("lit", "Enabled"):
                    bk["attrs"]["versioning"] = True
                    done = True
        elif tf == "aws_iam_role_policy_attachment" and {"role", "policy_arn"} == set(at):
            k, v = hcl.evaluate(at["role"].raw)
            role = lookup(res, v if k == "ref" else None, {"aws_iam_role"})
            k2, arn = hcl.evaluate(at["policy_arn"].raw)
            if role and k2 == "lit" and isinstance(arn, str):
                short = next((s for s, a_ in POLICY_ARNS.items() if a_ == arn), arn)
                role["attrs"].setdefault("managed_policies", []).append(short)
                done = True
        if not done:
            owner = None
            for key in ("bucket", "role", "subnet_id", "volume_id", "target_group_arn"):
                if key in at:
                    k, v = hcl.evaluate(at[key].raw)
                    if k == "ref" and (v[0], v[1]) in res.index:
                        owner = res.index[(v[0], v[1])]["id"]
            res.raw.append({"kind": "resource", "text": b.raw, **({"owner": owner} if owner else {})})
            res.report.append({"addr": f"{tf}.{name}", "status": "raw", "detail": "companion resource did not match a visual connection"})

    for name, role in res.profiles.items():
        if name not in res.used_profiles:
            res.raw.append({"kind": "resource", "text": f'resource "aws_iam_instance_profile" "{name}" {{ role = {role["type"]}.{role["name"]}.name }}', "owner": role["id"]})
    for name, subs in res.groups.items():
        if name not in res.used_groups:
            res.raw.append({"kind": "resource", "text": "# aws_db_subnet_group." + name + " is not used by an aws_db_instance", "owner": subs[0]["id"]})

    # fill report statuses
    for r in res.report:
        r.pop("block", None)
    for n in res.nodes:
        if n["type"] != "raw" and n["extra"]:
            for r in res.report:
                if r["addr"] == f"{n['type']}.{n['name']}":
                    r["status"] = "partial"
                    r["detail"] = f"{len(n['extra'])} item(s) kept verbatim: " + ", ".join(sorted({e['key'] for e in n['extra']}))
    for n in res.nodes:
        for k, v in list(n["attrs"].items()):
            pass
    return res


# ======================================================================
# validation
# ======================================================================

def cidr_ok(v):
    try:
        ipaddress.ip_network(v, strict=True)
        return True
    except (ValueError, TypeError):
        return False


def net(v):
    try:
        return ipaddress.ip_network(v, strict=True)
    except (ValueError, TypeError):
        return None


def validate(graph, types=None):
    ctx = Ctx(graph, types or TYPES)
    region = graph["settings"].get("region", "us-east-1")
    issues = []

    def add(node, sev, code, msg, **kw):
        issues.append({"node": node["id"] if node else None, "sev": sev, "code": code, "msg": msg, **kw})

    seen = {}
    for e in graph["edges"]:
        if e["from"] not in ctx.nodes or e["to"] not in ctx.nodes:
            add(None, "error", "dangling_edge", "A connection points at a resource that no longer exists.")

    for n in graph["nodes"]:
        spec = ctx.spec(n)
        tf = n["type"]
        a = n["attrs"]
        xk = {e["key"] for e in n.get("extra", []) if e["kind"] == "attr"}
        if not NAME_RE.match(n["name"] or ""):
            add(n, "error", "bad_name", "Name must start with a letter or underscore and use only letters, digits, - and _.", attr="__name")
        elif (tf, n["name"]) in seen:
            add(n, "error", "dup_name", f"Another {spec['label']} is already called '{n['name']}'.", attr="__name")
        seen[(tf, n["name"])] = n

        for at in spec["attrs"]:
            key, kind = at["key"], at["kind"]
            if kind in ("const", "tags"):
                continue
            v = a.get(key)
            empty = v is None or v == "" or (kind in ("list", "multiselect") and not v)
            shown = not at.get("show_if") or all(a.get(k, S_default(spec, k)) == val for k, val in at["show_if"].items())
            if at.get("required") and empty and key not in xk and shown:
                add(n, "error", "missing_attr", f"{at['label']} is required.", attr=key)
                continue
            if empty:
                continue
            if kind == "cidr" and not cidr_ok(v):
                add(n, "error", "bad_cidr", f"{at['label']} must be a valid CIDR such as 10.0.0.0/16 with no host bits set.", attr=key)
            if kind == "int":
                if at.get("min") is not None and v < at["min"] or at.get("max") is not None and v > at["max"]:
                    add(n, "error", "range", f"{at['label']} must be between {at.get('min')} and {at.get('max')}.", attr=key)
            if kind == "select" and at.get("options") and v not in at["options"]:
                add(n, "warn", "custom_value", f"{v} is not one of the usual choices for {at['label'].lower()}.", attr=key)

        for p in spec["ports"]:
            srcs = ctx.src(n, p["key"])
            for s in srcs:
                if s["type"] not in p["target"]:
                    add(n, "error", "bad_edge", f"{p['label']} cannot take a {ctx.spec(s)['label']}.", port=p["key"])
            if p["required"] and p.get("tf_attr") in xk:
                continue
            need = p.get("min", 1) if p["multi"] else 1
            if p["required"] and len(srcs) < need:
                msg = f"{p['label']} must be connected." if need == 1 else f"Connect at least {need} {p['label'].lower()}."
                add(n, "error", "missing_port", msg, port=p["key"])
            if not p["multi"] and len(srcs) > 1:
                add(n, "error", "too_many", f"{p['label']} takes one connection.", port=p["key"])

        VALIDATORS.get(tf, lambda *x: None)(n, ctx, add, region)

    cyc = find_cycle(graph, ctx)
    if cyc:
        names = " -> ".join(ctx.nodes[i]["name"] for i in cyc)
        add(ctx.nodes[cyc[0]], "error", "cycle", f"Circular dependency: {names}.")
    return issues


def S_default(spec, key):
    for a in spec["attrs"]:
        if a["key"] == key:
            return a.get("default")


def az_region_check(n, ctx, add, region, key="availability_zone"):
    v = n["attrs"].get(key)
    if v and len(v) > 1 and not v.startswith(region):
        add(n, "warn", "az_region", f"{v} is not in {region}.", attr=key)


def v_vpc(n, ctx, add, region):
    net_ = net(n["attrs"].get("cidr_block"))
    if net_ and not 16 <= net_.prefixlen <= 28:
        add(n, "error", "vpc_size", "A VPC CIDR must be between /16 and /28.", attr="cidr_block")


def v_subnet(n, ctx, add, region):
    sn = net(n["attrs"].get("cidr_block"))
    vpc = ctx.one(n, "vpc")
    az_region_check(n, ctx, add, region)
    if sn and vpc:
        vn = net(vpc["attrs"].get("cidr_block"))
        if vn and not (sn.version == vn.version and sn.subnet_of(vn)):
            add(n, "error", "subnet_outside_vpc", f"{sn} is outside the VPC range {vn}.", attr="cidr_block")
        for o in ctx.g["nodes"]:
            if o is not n and o["type"] == "aws_subnet" and ctx.one(o, "vpc") is vpc:
                on = net(o["attrs"].get("cidr_block"))
                if on and on.version == sn.version and sn.overlaps(on) and o["id"] < n["id"]:
                    add(n, "error", "subnet_overlap", f"{sn} overlaps {o['name']} ({on}).", attr="cidr_block")
    if n["attrs"].get("map_public_ip_on_launch") and ctx.one(n, "route_table") and not ctx.is_public_subnet(n):
        add(n, "warn", "public_ip_no_igw", "Auto-assigned public IPs will not be reachable: this subnet's route table has no internet route.", attr="map_public_ip_on_launch")
    vp = ctx.one(n, "vpc")
    if vp and sn is not None and not n["attrs"].get("availability_zone"):
        pass


def v_sg(n, ctx, add, region):
    for kind in ("ingress", "egress"):
        for i, r in enumerate(n["attrs"].get(kind) or []):
            if r.get("sg"):
                if r["sg"] not in ctx.nodes:
                    add(n, "error", "rule_sg_missing", f"A {kind} rule references a security group that no longer exists.", attr=kind)
                continue
            if r.get("cidr") and not cidr_ok(r["cidr"]):
                add(n, "error", "bad_cidr", f"{kind.capitalize()} rule {i + 1}: invalid CIDR.", attr=kind)
            if not r.get("cidr"):
                add(n, "error", "rule_source", f"{kind.capitalize()} rule {i + 1} needs a CIDR or a security group.", attr=kind)
            if kind == "ingress" and r.get("cidr") in ("0.0.0.0/0", "::/0"):
                lo, hi = int(r.get("from_port", 0)), int(r.get("to_port", 0))
                admin = [p for p in (22, 3389) if lo <= p <= hi]
                if r.get("protocol") == "-1" or (r.get("protocol") in ("tcp", "-1") and admin):
                    what = "all traffic" if r.get("protocol") == "-1" else ("SSH" if 22 in admin else "RDP")
                    add(n, "warn", "open_admin", f"Inbound rule {i + 1} opens {what} to the whole internet.", attr="ingress")


def v_instance(n, ctx, add, region):
    a = n["attrs"]
    if not ctx.src(n, "security_groups"):
        add(n, "warn", "no_sg", "No security group attached. AWS will use the VPC default group.", port="security_groups")
    sub = ctx.one(n, "subnet")
    if a.get("associate_public_ip_address") and sub and ctx.one(sub, "route_table") and not ctx.is_public_subnet(sub):
        add(n, "warn", "public_ip_private", "A public IP won't help here: the subnet has no internet route.", attr="associate_public_ip_address")
    if a.get("ami_mode", "latest_al2023") == "latest_al2023" and re.match(r"^[a-z]+\d+g[a-z]*\.", a.get("instance_type") or ""):
        add(n, "error", "arch_mismatch", "This image is x86_64 but the instance type is Graviton (arm64).", attr="instance_type")
    if a.get("ami_mode") == "custom" and not a.get("ami") and "ami" not in {e["key"] for e in n.get("extra", [])}:
        add(n, "error", "missing_attr", "AMI id is required for a custom image.", attr="ami")
    if a.get("new_key") and a.get("key_name"):
        add(n, "warn", "key_both", "The key pair name is ignored while \"Create a new SSH key pair\" is on.", attr="key_name")
    if a.get("install_docker") and not a.get("user_data") and not a.get("associate_public_ip_address"):
        add(n, "warn", "docker_no_ip", "Docker will install, but without a public IP Orcastrator cannot connect to this server.",
            attr="associate_public_ip_address")
    if not a.get("imdsv2"):
        add(n, "warn", "imdsv1", "IMDSv2 is not required; instance metadata is exposed to SSRF-style attacks.", attr="imdsv2")


def v_ebs(n, ctx, add, region):
    if not ctx.one(n, "instance") and not n["attrs"].get("availability_zone"):
        add(n, "error", "missing_attr", "Pick an availability zone, or attach the volume to an instance.", attr="availability_zone")
    if n["attrs"].get("encrypted") is False:
        add(n, "warn", "ebs_plain", "Volume is not encrypted.", attr="encrypted")
    az_region_check(n, ctx, add, region)


def v_lb(n, ctx, add, region):
    subs = ctx.src(n, "subnets")
    azs = {s["attrs"].get("availability_zone") for s in subs if s["attrs"].get("availability_zone")}
    if len(subs) >= 2 and len(azs) < 2:
        add(n, "error", "lb_az", "A load balancer needs subnets in at least two availability zones.", port="subnets")
    if not n["attrs"].get("internal") and any(not ctx.is_public_subnet(s) for s in subs):
        add(n, "warn", "lb_private_subnet", "Internet-facing load balancers need subnets with a route to an internet gateway.", port="subnets")
    if not ctx.src(n, "security_groups"):
        add(n, "warn", "no_sg", "No security group attached.", port="security_groups")


def v_listener(n, ctx, add, region):
    lb = ctx.one(n, "lb")
    if n["attrs"].get("protocol") == "HTTP" and lb and not lb["attrs"].get("internal"):
        add(n, "warn", "plain_http", "This listener serves plain HTTP on an internet-facing load balancer.", attr="protocol")


def v_nat(n, ctx, add, region):
    sub = ctx.one(n, "subnet")
    if sub and not ctx.is_public_subnet(sub):
        add(n, "warn", "nat_private", "A NAT gateway belongs in a public subnet (route table with an internet route).", port="subnet")
    eip = ctx.one(n, "eip")
    if eip and sum(1 for o in ctx.g["nodes"] if o["type"] == "aws_nat_gateway" and ctx.one(o, "eip") is eip) > 1:
        add(n, "error", "eip_shared", "An Elastic IP can only serve one NAT gateway.", port="eip")


def v_igw(n, ctx, add, region):
    vpc = ctx.one(n, "vpc")
    if vpc and sum(1 for o in ctx.g["nodes"] if o["type"] == "aws_internet_gateway" and ctx.one(o, "vpc") is vpc) > 1:
        add(n, "error", "igw_dup", "A VPC can have only one internet gateway.", port="vpc")


def v_db(n, ctx, add, region):
    a = n["attrs"]
    subs = ctx.src(n, "subnets")
    azs = {s["attrs"].get("availability_zone") for s in subs if s["attrs"].get("availability_zone")}
    if len(subs) >= 2 and len(azs) < 2:
        add(n, "error", "db_az", "A DB subnet group needs subnets in at least two availability zones.", port="subnets")
    if a.get("publicly_accessible"):
        add(n, "warn", "db_public", "Database is publicly accessible.", attr="publicly_accessible")
    if a.get("storage_encrypted") is False:
        add(n, "warn", "db_plain", "Storage is not encrypted.", attr="storage_encrypted")
    if a.get("identifier") and not re.fullmatch(r"[a-z][a-z0-9\-]{0,62}", a["identifier"]):
        add(n, "error", "db_ident", "Identifier: lowercase letters, digits and hyphens, starting with a letter.", attr="identifier")


def v_s3(n, ctx, add, region):
    b = n["attrs"].get("bucket") or ""
    if b and not re.fullmatch(r"[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]", b):
        add(n, "error", "bucket_name", "Bucket names are 3-63 characters: lowercase letters, digits, dots and hyphens.", attr="bucket")
    if not n["attrs"].get("block_public_access"):
        add(n, "warn", "s3_public", "Public access is not blocked on this bucket.", attr="block_public_access")


VALIDATORS = {
    "aws_vpc": v_vpc, "aws_subnet": v_subnet, "aws_security_group": v_sg, "aws_instance": v_instance,
    "aws_ebs_volume": v_ebs, "aws_lb": v_lb, "aws_lb_listener": v_listener, "aws_nat_gateway": v_nat,
    "aws_internet_gateway": v_igw, "aws_db_instance": v_db, "aws_s3_bucket": v_s3,
}


# ======================================================================
# provider facade
# ======================================================================

class AwsProvider:
    name = "aws"
    label = "AWS"
    icon = "aws_cloud"

    def schema(self):
        return {"name": self.name, "label": self.label, "icon": self.icon, "regions": S.REGIONS,
                "categories": S.CATEGORIES, "types": S.TYPES, "raw": S.RAW_TYPE,
                "policies": list(POLICY_ARNS)}

    generate = staticmethod(generate)
    parse = staticmethod(parse)
    validate = staticmethod(validate)


PROVIDER = AwsProvider()