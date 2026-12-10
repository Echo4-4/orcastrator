"""Duplicate a subtree (VPC + everything in it, say staging -> prod) with references re-wired."""
import copy
import ipaddress
from . import providers
from .model import Ctx, new_id

EXCLUSIVE = {"aws_eip"}  # sources that cannot be shared between clones


def remap_cidr(c, old, new):
    try:
        n, o, nw = ipaddress.ip_network(c), ipaddress.ip_network(old), ipaddress.ip_network(new)
        if n.version == o.version == nw.version and n.subnet_of(o):
            off = int(n.network_address) - int(o.network_address)
            return str(ipaddress.ip_network((int(nw.network_address) + off, n.prefixlen)))
    except ValueError:
        pass
    return c


def duplicate(graph, node_id, suffix, new_cidr=None):
    suffix = "".join(c if c.isalnum() else "_" for c in suffix.strip()) or "copy"
    ctx = Ctx(graph, providers.all_types())
    if node_id not in ctx.nodes:
        raise KeyError("no such node")
    sub, todo = {node_id}, [node_id]
    while todo:
        cur = todo.pop()
        for dst, _ in ctx.outgoing.get(cur, []):
            if dst not in sub:
                sub.add(dst)
                todo.append(dst)
        n = ctx.nodes[cur]
        if n["type"] == "aws_security_group":
            for o in graph["nodes"]:
                if o["id"] not in sub and any(r.get("sg") == cur for k in ("ingress", "egress") for r in o["attrs"].get(k) or []):
                    sub.add(o["id"])
                    todo.append(o["id"])
    for nid in list(sub):
        for p in ctx.spec(ctx.nodes[nid])["ports"]:
            for s in ctx.src(ctx.nodes[nid], p["key"]):
                if s["type"] in EXCLUSIVE:
                    sub.add(s["id"])

    idmap = {i: new_id() for i in sub}
    old_vpc = next((ctx.nodes[i] for i in sub if ctx.nodes[i]["type"] == "aws_vpc"), None)
    old_cidr = old_vpc["attrs"].get("cidr_block") if old_vpc else None
    used = {(n["type"], n["name"]) for n in graph["nodes"]}
    out = copy.deepcopy(graph)
    xs = [ctx.nodes[i].get("x", 0) + (ctx.nodes[i].get("w") or 190) for i in sub]
    xmin = min(ctx.nodes[i].get("x", 0) for i in sub)
    dx = max(xs) - xmin + 100
    created, warnings = [], []
    for i in [n["id"] for n in graph["nodes"] if n["id"] in sub]:
        n = copy.deepcopy(ctx.nodes[i])
        n["id"] = idmap[i]
        base = f"{n['name']}_{suffix}"
        name, k = base, 2
        while (n["type"], name) in used:
            name, k = f"{base}_{k}", k + 1
        used.add((n["type"], name))
        n["name"] = name
        for key in ("name", "identifier", "bucket"):
            if isinstance(n["attrs"].get(key), str) and n["attrs"][key] and n["type"] != "raw":
                n["attrs"][key] = f"{n['attrs'][key]}-{suffix.replace('_', '-')}"
        if new_cidr and old_cidr:
            if n["attrs"].get("cidr_block"):
                n["attrs"]["cidr_block"] = remap_cidr(n["attrs"]["cidr_block"], old_cidr, new_cidr) \
                    if n["type"] != "aws_vpc" else new_cidr
            for kind in ("ingress", "egress"):
                for r in n["attrs"].get(kind) or []:
                    if r.get("cidr"):
                        r["cidr"] = remap_cidr(r["cidr"], old_cidr, new_cidr)
        for kind in ("ingress", "egress"):
            for r in n["attrs"].get(kind) or []:
                if r.get("sg") in idmap:
                    r["sg"] = idmap[r["sg"]]
        if "x" in n:
            n["x"] += dx
        out["nodes"].append(n)
        created.append(n["id"])
    for e in graph["edges"]:
        if e["to"] in sub:
            out["edges"].append({"id": f"e_{new_id()[2:]}", "from": idmap.get(e["from"], e["from"]), "to": idmap[e["to"]], "port": e["port"]})
    if old_vpc and not new_cidr:
        warnings.append("The copy reuses the same VPC CIDR. Change it if the two VPCs will ever be peered.")
    return out, created, warnings
