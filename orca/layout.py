"""Auto-layout: VPC frames contain subnet frames, which contain the resources in them."""
from .model import Ctx
from . import providers

CARD_W, CARD_H, GAP, HEAD, PAD = 190, 64, 16, 46, 20
BAND_ORDER = ["aws_internet_gateway", "aws_route_table", "aws_security_group"]


def subnet_of(n, ctx):
    for p in ctx.spec(n)["ports"]:
        if p["kind"] != "assoc" and not p["multi"] and "aws_subnet" in p["target"]:
            s = ctx.one(n, p["key"])
            if s:
                return s
    for p in ctx.spec(n)["ports"]:
        if p["kind"] == "assoc" and p["target"] == ["aws_instance"]:
            s = ctx.one(n, p["key"])
            if s:
                return subnet_of(s, ctx)
    return None


def grid(items, cols, x, y):
    for i, n in enumerate(items):
        n["x"] = x + (i % cols) * (CARD_W + GAP)
        n["y"] = y + (i // cols) * (CARD_H + GAP)
        n["w"], n["h"] = CARD_W, CARD_H
    rows = (len(items) + cols - 1) // cols
    return rows * (CARD_H + GAP) - (GAP if rows else 0), min(cols, len(items)) * (CARD_W + GAP) - GAP if items else 0


def generic_layout(graph, ctx):
    """Containers (resource group > network > subnet, namespace, ...) hold what points at them."""
    nodes = [n for n in graph["nodes"] if not providers.is_visual(n)]
    is_c = lambda n: bool(ctx.spec(n).get("container"))  # noqa: E731
    memo = {}

    def parent(n, seen=()):
        if n["id"] in memo:
            return memo[n["id"]]
        best, bd = None, -1
        for p in ctx.spec(n)["ports"]:
            for s in ctx.src(n, p["key"]):
                if is_c(s) and s["id"] not in seen:
                    d = depth(s, seen + (n["id"],))
                    if d > bd:
                        best, bd = s, d
        memo[n["id"]] = best
        return best

    def depth(n, seen=()):
        d, cur, guard = 0, n, 0
        while guard < 10:
            p = parent(cur, seen + (n["id"],)) if cur["id"] not in seen else None
            if not p:
                break
            d, cur, guard = d + 1, p, guard + 1
        return d

    kids = {}
    for n in nodes:
        p = parent(n)
        kids.setdefault(p["id"] if p else None, []).append(n)

    def place(c, x, y):
        """Lay a container out at (x, y); returns (w, h)."""
        mine = sorted(kids.get(c["id"], []), key=lambda n: (is_c(n), n["name"]))
        leaves = [n for n in mine if not is_c(n)]
        subs = [n for n in mine if is_c(n)]
        cols = 1 if len(leaves) <= 1 else 3 if len(leaves) > 4 else 2
        cy = y + HEAD
        w = max(c.get("w") if False else 0, PAD * 2 + cols * CARD_W + (cols - 1) * GAP)
        if leaves:
            hh, ww = grid(leaves, cols, x + PAD, cy)
            cy += hh + GAP * 2
            w = max(w, ww + PAD * 2)
        rx, row_h = x + PAD, 0
        for s in subs:
            sw, sh = place(s, rx, cy)
            rx += sw + GAP * 2
            row_h = max(row_h, sh)
            w = max(w, rx - GAP * 2 - x + PAD)
        cy += row_h + (GAP if subs else 0)
        c["x"], c["y"], c["w"], c["h"] = x, y, max(w, 300), max(cy + PAD - y, 170)
        return c["w"], c["h"]

    y, right = 40, 40
    for r in [n for n in kids.get(None, []) if is_c(n)]:
        w, h = place(r, 40, y)
        y += h + 60
        right = max(right, 40 + w)
    loose = [n for n in kids.get(None, []) if not is_c(n)] + [n for n in graph["nodes"] if providers.is_visual(n)]
    for i, n in enumerate(loose):
        n["x"], n["y"], n["w"], n["h"] = right + 80 + (i % 2) * (CARD_W + GAP), 40 + (i // 2) * (CARD_H + GAP), CARD_W, CARD_H


def autolayout(graph, only=None):
    ctx = Ctx(graph, providers.all_types())
    nodes = graph["nodes"]
    missing = [n["id"] for n in nodes if "x" not in n]
    only = set(only) if only is not None else set(missing)
    if not only:
        return
    if len(only) < len(nodes):
        place_new(graph, ctx, only)
        return

    if graph["settings"].get("provider", "aws") != "aws":
        return generic_layout(graph, ctx)
    vpcs = [n for n in nodes if n["type"] == "aws_vpc"]
    placed = set()
    cy = 40
    for vpc in vpcs:
        subs = sorted([n for n in nodes if n["type"] == "aws_subnet" and ctx.one(n, "vpc") is vpc],
                      key=lambda s: (s["attrs"].get("availability_zone", ""), s["name"]))
        inside = {s["id"]: [] for s in subs}
        band_a, band_b = [], []
        for n in nodes:
            if n is vpc or n["type"] == "aws_subnet" or n["type"] in ("aws_eip", "raw"):
                continue
            if ctx.vpc_of(n) is not vpc:
                continue
            sn = subnet_of(n, ctx)
            if sn and sn["id"] in inside:
                inside[sn["id"]].append(n)
            elif any(p["key"] == "vpc" and ctx.src(n, "vpc") for p in ctx.spec(n)["ports"]) and n["type"] != "aws_lb_target_group":
                band_a.append(n)
            else:
                band_b.append(n)
        band_a.sort(key=lambda n: (BAND_ORDER.index(n["type"]) if n["type"] in BAND_ORDER else 9, n["name"]))
        x0 = 40 + PAD
        y = cy + HEAD
        ha, wa = grid(band_a, 4, x0, y)
        y += ha + GAP * 2 if band_a else 0
        # subnet frames, wrapped into rows
        row_w, row_h, rx, ry, max_w = 0, 0, x0, y, wa
        for s in subs:
            kids = inside[s["id"]]
            cols = 1 if len(kids) <= 1 else 2
            w = max(s.get("w") or 0, PAD * 2 + cols * CARD_W + (cols - 1) * GAP, 260) if False else max(260, PAD * 2 + cols * CARD_W + (cols - 1) * GAP)
            h = max(190, HEAD + (((len(kids) + cols - 1) // cols) * (CARD_H + GAP)) + PAD)
            if rx > x0 and rx + w > x0 + 1040:
                rx, ry = x0, ry + row_h + GAP * 2
                row_h = 0
            s["x"], s["y"], s["w"], s["h"] = rx, ry, w, h
            grid(kids, cols, rx + PAD, ry + HEAD)
            rx += w + GAP * 2
            row_h = max(row_h, h)
            max_w = max(max_w, rx - GAP * 2 - x0)
        y = ry + row_h + (GAP * 2 if subs else 0)
        hb, wb = grid(band_b, 4, x0, y)
        y += hb + GAP if band_b else 0
        max_w = max(max_w, wb)
        vpc["x"], vpc["y"] = 40, cy
        vpc["w"] = max(540, max_w + PAD * 2)
        vpc["h"] = max(300, y + PAD - cy)
        placed.update([vpc["id"]] + [s["id"] for s in subs] + [n["id"] for k in inside.values() for n in k]
                      + [n["id"] for n in band_a + band_b])
        cy += vpc["h"] + 60
    right = max([n["x"] + n["w"] for n in nodes if n["id"] in placed] or [40]) + 80
    rest = [n for n in nodes if n["id"] not in placed]
    for i, n in enumerate(rest):
        n["x"], n["y"], n["w"], n["h"] = right + (i % 2) * (CARD_W + GAP), 40 + (i // 2) * (CARD_H + GAP), CARD_W, CARD_H


def place_new(graph, ctx, ids):
    old = [n for n in graph["nodes"] if n["id"] not in ids and "x" in n]
    right = max([n["x"] + (n.get("w") or CARD_W) for n in old] or [0]) + 80
    y = 40
    for n in graph["nodes"]:
        if n["id"] in ids:
            spec = ctx.spec(n)
            w, h = (spec["size"] if spec.get("container") else (CARD_W, CARD_H))
            n["x"], n["y"], n["w"], n["h"] = right, y, w, h
            y += h + GAP
