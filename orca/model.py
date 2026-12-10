"""Graph model: the canonical source of truth.

graph = {
  "schema": 1,
  "project": {"id", "name"},
  "settings": {"provider", "region", "profile", "role_arn"},
  "nodes": [{"id", "type", "name", "attrs", "extra", "x", "y", "w", "h"}],
  "edges": [{"id", "from", "to", "port"}],      # from = provider of the value, to = consumer
  "raw_blocks": [{"kind", "text", "owner"?}],   # opaque HCL kept verbatim
  "nolink": [{"from", "to", "port"}],            # connections removed by the user; auto-wire skips them
  "gen_hash": "..."                             # hash of the HCL last generated from this graph
}
"""
import json
import os
import re
import time
import uuid
from collections import defaultdict
from pathlib import Path

SCHEMA_VERSION = 1
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]*$")


def new_id(prefix="n"):
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


PROVIDER_REGION = {"aws": "us-east-1", "azure": "eastus", "gcp": "us-central1", "docker": "", "kubernetes": ""}


def empty_graph(name="untitled", pid=None, provider="aws"):
    return {
        "schema": SCHEMA_VERSION,
        "project": {"id": pid or slug(name), "name": name},
        "settings": {"provider": provider, "region": PROVIDER_REGION.get(provider, ""), "profile": "", "role_arn": ""},
        "nodes": [], "edges": [], "raw_blocks": [], "gen_hash": "",
        # connections the user removed on purpose: auto-wiring never recreates these
        "nolink": [],
    }


def slug(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s or "project"


class Ctx:
    """Indexed read view over a graph, shared by generator, validator and layout."""

    def __init__(self, graph, types):
        self.g = graph
        self.types = types
        self.nodes = {n["id"]: n for n in graph["nodes"]}
        self.by_addr = {(n["type"], n["name"]): n for n in graph["nodes"]}
        self.incoming = defaultdict(list)
        self.outgoing = defaultdict(list)
        for e in graph["edges"]:
            self.incoming[(e["to"], e["port"])].append(e["from"])
            self.outgoing[e["from"]].append((e["to"], e["port"]))

    def spec(self, node):
        return self.types.get(node["type"]) or self.types["raw"]

    def src(self, node, port):
        return [self.nodes[i] for i in self.incoming.get((node["id"], port), []) if i in self.nodes]

    def one(self, node, port):
        s = self.src(node, port)
        return s[0] if s else None

    def ref(self, node, out="id"):
        return f"{node['type']}.{node['name']}.{out}"

    def vpc_of(self, node, _seen=None):
        """Walk ports until a VPC is found (subnet -> vpc, instance -> subnet -> vpc ...)."""
        _seen = _seen or set()
        if node["id"] in _seen:
            return None
        _seen.add(node["id"])
        if node["type"] == "aws_vpc":
            return node
        for port in self.spec(node)["ports"]:
            for s in self.src(node, port["key"]):
                v = self.vpc_of(s, _seen)
                if v:
                    return v
        return None

    def is_public_subnet(self, subnet):
        rt = self.one(subnet, "route_table")
        return bool(rt and self.src(rt, "igw"))

    def dependencies(self, node):
        """Ids this node must be created after (edges plus rule-level security-group refs)."""
        deps = []
        for port in self.spec(node)["ports"]:
            deps += [s["id"] for s in self.src(node, port["key"])]
        if node["type"] == "aws_security_group":
            for r in (node["attrs"].get("ingress") or []) + (node["attrs"].get("egress") or []):
                if r.get("sg") in self.nodes:
                    deps.append(r["sg"])
        return deps


def topo_order(graph, ctx):
    order, seen, state = [], set(), {}

    def visit(n):
        if state.get(n["id"]) == 2:
            return
        if state.get(n["id"]) == 1:
            return  # cycle: validator reports it, keep going
        state[n["id"]] = 1
        for d in ctx.dependencies(n):
            if d in ctx.nodes:
                visit(ctx.nodes[d])
        state[n["id"]] = 2
        order.append(n)

    for n in graph["nodes"]:
        visit(n)
    return order


def find_cycle(graph, ctx):
    color, stack = {}, []

    def dfs(nid):
        color[nid] = 1
        stack.append(nid)
        for d in ctx.dependencies(ctx.nodes[nid]):
            if d not in ctx.nodes:
                continue
            if color.get(d) == 1:
                return stack[stack.index(d):] + [d]
            if d not in color:
                r = dfs(d)
                if r:
                    return r
        color[nid] = 2
        stack.pop()
        return None

    for nid in ctx.nodes:
        if nid not in color:
            r = dfs(nid)
            if r:
                return r
    return None


# ------------------------------------------------------------------ store

class Store:
    """Projects live in ~/.orcastrator/projects/<id>/ as graph.json plus history/."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def dir(self, pid):
        if not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", pid):
            raise KeyError("bad project id")
        return self.root / pid

    def list(self):
        out = []
        for p in sorted(self.root.iterdir()):
            f = p / "graph.json"
            if f.exists():
                try:
                    g = json.loads(f.read_text())
                    out.append({"id": p.name, "name": g["project"]["name"], "nodes": len(g["nodes"]),
                                "provider": g.get("settings", {}).get("provider", "aws"),
                                "updated": int(f.stat().st_mtime)})
                except (ValueError, KeyError):
                    pass
        return sorted(out, key=lambda x: -x["updated"])

    def exists(self, pid):
        return (self.dir(pid) / "graph.json").exists()

    def load(self, pid):
        return json.loads((self.dir(pid) / "graph.json").read_text())

    def save(self, graph):
        pid = graph["project"]["id"]
        d = self.dir(pid)
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "graph.json.tmp"
        tmp.write_text(json.dumps(graph, indent=1))
        os.replace(tmp, d / "graph.json")

    def create(self, name, graph=None):
        base = slug(name)
        pid, i = base, 2
        while self.exists(pid):
            pid = f"{base}-{i}"
            i += 1
        g = graph or empty_graph(name, pid)
        g["project"] = {"id": pid, "name": name}
        self.save(g)
        return g

    def delete(self, pid):
        import shutil
        shutil.rmtree(self.dir(pid), ignore_errors=True)

    # versions
    def snapshot(self, graph, label=""):
        h = self.dir(graph["project"]["id"]) / "history"
        h.mkdir(exist_ok=True)
        n = len(list(h.glob("*.json"))) + 1
        ts = int(time.time())
        (h / f"{n:04d}.json").write_text(json.dumps({"label": label, "ts": ts, "graph": graph}))
        return {"version": n, "label": label, "ts": ts}

    def versions(self, pid):
        h = self.dir(pid) / "history"
        out = []
        if h.exists():
            for f in sorted(h.glob("*.json")):
                d = json.loads(f.read_text())
                out.append({"version": int(f.stem), "label": d.get("label", ""), "ts": d["ts"],
                            "nodes": len(d["graph"]["nodes"])})
        return out

    def restore(self, pid, version):
        f = self.dir(pid) / "history" / f"{int(version):04d}.json"
        return json.loads(f.read_text())["graph"]