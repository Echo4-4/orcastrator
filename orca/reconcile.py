"""Raw Terraform -> graph. Parse, diff against the current graph, merge.

Classification: added / deleted / changed (attributes) / rewired (connections) /
renamed (ambiguous, needs a choice) / raw (kept verbatim, never dropped).
"""
import copy
from . import providers
from .hcl import HCLError
from .layout import autolayout
from .model import new_id

SKIP = {"tags"}


def canon(v):
    return None if v in ("", [], {}, None) else v


def effective(spec, attrs, key):
    v = attrs.get(key)
    a = next((x for x in spec["attrs"] if x["key"] == key), {})
    if v is None:
        v = a.get("tf_default")
        if v is None and a.get("kind") == "bool":
            v = False
    return canon(v)


def similarity(a, b):
    keys = (set(a) | set(b)) - SKIP
    if not keys:
        return 0
    return sum(1 for k in keys if canon(a.get(k)) == canon(b.get(k))) / len(keys)


def names(ctx_nodes, ids):
    return sorted(ctx_nodes[i]["name"] for i in ids if i in ctx_nodes)


def edge_map(nodes_by_id, edges):
    m = {}
    for e in edges:
        if e["from"] in nodes_by_id and e["to"] in nodes_by_id:
            m.setdefault((e["to"], e["port"]), set()).add(e["from"])
    return m


def reconcile(graph, text, base_hash=None, resolutions=None, merge=False):
    full = graph                      # diagram-only nodes (icon library) are not in Terraform: set aside, restore after
    graph = providers.strip_visual(full)
    visual = [n for n in full["nodes"] if providers.is_visual(n)]
    provider = providers.get(graph["settings"].get("provider", "aws"))
    types = providers.all_types()
    resolutions = resolutions or {}
    try:
        res = provider.parse(text, graph["settings"].get("region", "us-east-1"))
    except HCLError as e:
        return {"ok": False, "error": str(e), "line": e.line}

    conflicts = []
    cur = provider.generate(graph)
    if base_hash and base_hash != cur["hash"]:
        conflicts.append({"kind": "stale", "msg": "The diagram changed after you opened this code. Applying will overwrite those changes."})

    old_by = {(n["type"], n["name"]): n for n in graph["nodes"]}
    new_by = {(n["type"], n["name"]): n for n in res.nodes}
    removed = [k for k in old_by if k not in new_by]
    added = [k for k in new_by if k not in old_by]

    rename = {}  # new key -> old key
    for rk in removed:
        cands = [(similarity(old_by[rk]["attrs"], new_by[ak]["attrs"]), ak) for ak in added
                 if ak[0] == rk[0] and ak not in rename and ak[0] != "raw"]
        cands = [c for c in cands if c[0] >= 0.5]
        if not cands:
            continue
        score, ak = max(cands)
        key = f"rename:{rk[0]}.{rk[1]}"
        choice = resolutions.get(key)
        if choice == "rename":
            rename[ak] = rk
        elif choice != "replace":
            conflicts.append({"kind": "ambiguous", "key": key, "old": f"{rk[0]}.{rk[1]}", "new": f"{ak[0]}.{ak[1]}",
                              "msg": f"{rk[1]} disappeared and {ak[1]} appeared with similar settings. Is this a rename?",
                              "choices": ["rename", "replace"]})
    renamed_old = set(rename.values())
    pending = [c for c in conflicts if not (c["kind"] == "stale" and resolutions.get("stale") == "apply")]

    # ---- merge
    used_ids = {n["id"] for n in graph["nodes"]}
    id_map, nodes = {}, []
    pre = {}
    for key, nn in new_by.items():
        ok = rename.get(key) or (key if key in old_by else None)
        if ok:
            pre[nn["id"]] = old_by[ok]["id"]

    def remap_rules(v):
        if not isinstance(v, list):
            return v
        return [({**r, "sg": pre.get(r["sg"], r["sg"])} if isinstance(r, dict) and r.get("sg") else r) for r in v]

    report = {"added": [], "deleted": [], "changed": [], "rewired": [], "renamed": [], "raw": [],
              "warnings": list(res.warnings), "unchanged": 0}
    for key, nn in new_by.items():
        ok = rename.get(key) or (key if key in old_by else None)
        o = old_by.get(ok) if ok else None
        spec = types.get(nn["type"]) or types["raw"]
        if o:
            id_map[nn["id"]] = o["id"]
            node = copy.deepcopy(o)
            changes = []
            if ok != key:
                report["renamed"].append({"id": o["id"], "old": f"{ok[0]}.{ok[1]}", "new": f"{key[0]}.{key[1]}"})
                node["name"] = nn["name"]
            for k in (set(o["attrs"]) | set(nn["attrs"])):
                if nn["type"] == "raw":
                    if o["attrs"].get(k) != nn["attrs"].get(k):
                        changes.append({"key": k, "old": "…", "new": "…"})
                    continue
                ov, nv = effective(spec, o["attrs"], k), effective(spec, nn["attrs"], k)
                if k in ("ingress", "egress"):
                    nv = canon(remap_rules(nv))
                if k == "tags":
                    ov, nv = canon(o["attrs"].get("tags")), canon(nn["attrs"].get("tags"))
                if ov != nv:
                    changes.append({"key": k, "old": ov, "new": nv})
                    if nn["attrs"].get(k) is None:
                        node["attrs"].pop(k, None)
                    else:
                        node["attrs"][k] = nn["attrs"][k]
            if o.get("extra", []) != nn.get("extra", []):
                changes.append({"key": "raw items", "old": len(o.get("extra", [])), "new": len(nn.get("extra", []))})
                node["extra"] = nn.get("extra", [])
            if nn["type"] == "raw":
                node["attrs"] = nn["attrs"]
            if changes:
                report["changed"].append({"id": o["id"], "addr": f"{nn['type']}.{nn['name']}", "attrs": changes})
            else:
                report["unchanged"] += 1
            nodes.append(node)
        else:
            nid = nn["id"] if nn["id"] not in used_ids else new_id()
            used_ids.add(nid)
            id_map[nn["id"]] = nid
            node = copy.deepcopy(nn)
            node["id"] = nid
            nodes.append(node)
            report["added"].append({"id": nid, "addr": f"{nn['type']}.{nn['name']}", "type": nn["type"]})
        if nn["type"] == "raw":
            report["raw"].append({"addr": f"{nn['attrs'].get('tf')}.{nn['name']}", "detail": "kept verbatim"})

    if merge:  # import-into-existing never deletes
        for key in removed:
            if key not in renamed_old:
                keep = copy.deepcopy(old_by[key])
                id_map[keep["id"]] = keep["id"]
                nodes.append(keep)
    else:
        for key in removed:
            if key not in renamed_old:
                report["deleted"].append({"id": old_by[key]["id"], "addr": f"{key[0]}.{key[1]}"})

    ids = {n["id"] for n in nodes}
    for n in nodes:
        for kind in ("ingress", "egress"):
            for r in n["attrs"].get(kind) or []:
                if r.get("sg"):
                    r["sg"] = id_map.get(r["sg"], r["sg"])
                    if r["sg"] not in ids:
                        r.pop("sg")

    edges, seen = [], set()
    for e in res.edges:
        f, t = id_map.get(e["from"]), id_map.get(e["to"])
        if f in ids and t in ids and (f, t, e["port"]) not in seen:
            seen.add((f, t, e["port"]))
            edges.append({"id": f"e_{f[2:]}_{t[2:]}_{e['port']}", "from": f, "to": t, "port": e["port"]})
    if merge:
        for e in graph["edges"]:
            k = (e["from"], e["to"], e["port"])
            if k not in seen and e["from"] in ids and e["to"] in ids and not any(
                    x[1] == e["to"] and x[2] == e["port"] for x in seen):
                seen.add(k)
                edges.append(e)

    # rewired: compare per (consumer, port)
    nb = {n["id"]: n for n in nodes}
    om, nm = edge_map({n["id"]: n for n in graph["nodes"]}, graph["edges"]), edge_map(nb, edges)
    for k in set(om) | set(nm):
        if k[0] not in nb or any(a["id"] == k[0] for a in report["added"]):
            continue
        if om.get(k, set()) != nm.get(k, set()):
            old_nodes = {n["id"]: n for n in graph["nodes"]}
            report["rewired"].append({"id": k[0], "addr": f"{nb[k[0]]['type']}.{nb[k[0]]['name']}", "port": k[1],
                                      "old": names(old_nodes, om.get(k, set())), "new": names(nb, nm.get(k, set()))})

    out = copy.deepcopy(graph)
    out["nodes"], out["edges"] = nodes, edges
    out["raw_blocks"] = [dict(b, **({"owner": id_map.get(b["owner"], b["owner"])} if b.get("owner") else {}))
                         for b in res.raw]
    st = out["settings"]
    for k in ("terraform_raw", "provider_raw"):
        st.pop(k, None)
    st.update(res.settings)
    keep_ids = {n["id"] for n in out["nodes"]}
    out["nodes"] += copy.deepcopy(visual)
    vis_ids = {n["id"] for n in visual}
    all_ids = keep_ids | vis_ids
    out["edges"] += [e for e in full["edges"] if (e["from"] in vis_ids or e["to"] in vis_ids)
                     and e["from"] in all_ids and e["to"] in all_ids]
    out["nolink"] = [x for x in full.get("nolink", []) if x["from"] in all_ids and x["to"] in all_ids]
    autolayout(out, only=[a["id"] for a in report["added"]] or None)
    return {"ok": True, "graph": out, "report": report, "conflicts": pending,
            "parse": [{k: v for k, v in r.items() if k != "block"} for r in res.report]}


def import_new(graph, text):
    """Replace the whole diagram with the contents of some Terraform."""
    empty = copy.deepcopy(graph)
    empty["nodes"], empty["edges"], empty["raw_blocks"], empty["nolink"] = [], [], [], []
    return reconcile(empty, text)
