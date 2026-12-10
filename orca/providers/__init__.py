"""Provider registry. Each provider exposes schema(), generate(graph), parse(text, region) and
validate(graph); a graph belongs to one provider (settings.provider) and node type ids are
Terraform resource types, which are already namespaced by provider.

Diagram-only nodes (type "orca_*", such as the AWS icon library) never reach a provider: they are
stripped before generate/validate and are always kept when code is applied back to the diagram.
"""
from .aws import PROVIDER as _AWS
from .generic_schemas import AZURE, DOCKER, GCP, K8S

REGISTRY = {"aws": _AWS, "azure": AZURE, "gcp": GCP, "docker": DOCKER, "kubernetes": K8S}
# graph settings.provider -> registry key (the generic ones carry the terraform provider name internally)


def get(name="aws"):
    return REGISTRY.get(name) or REGISTRY["aws"]


def all_schemas():
    out = []
    for key, p in REGISTRY.items():
        s = p.schema()
        s["name"] = key
        out.append(s)
    return out


def all_types():
    out = {}
    for p in REGISTRY.values():
        s = p.schema()
        out.update({t["tf"]: t for t in s["types"]})
        out["raw"] = s["raw"]
    return out


def is_visual(node):
    return str(node.get("type", "")).startswith("orca_")


def strip_visual(graph):
    """Shallow copy of the graph without diagram-only nodes and the edges that touch them."""
    vis = {n["id"] for n in graph["nodes"] if is_visual(n)}
    if not vis:
        return graph
    g = dict(graph)
    g["nodes"] = [n for n in graph["nodes"] if n["id"] not in vis]
    g["edges"] = [e for e in graph["edges"] if e["from"] not in vis and e["to"] not in vis]
    return g
