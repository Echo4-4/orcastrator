"""Minimal HCL2 parser, stdlib only.

It understands what Orcastrator needs for the Terraform -> graph direction:
blocks with labels, attributes, comments, heredocs, interpolated strings.
Every attribute and block keeps its raw source text, so anything that cannot
be mapped onto the graph can be attached verbatim instead of being dropped.
"""
import re
import json

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*")
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
REF = re.compile(r"^((?:data\.)?[a-z][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_\-]*)(?:\.([A-Za-z_][A-Za-z0-9_]*))?$")


class HCLError(Exception):
    def __init__(self, msg, line=None):
        super().__init__(msg)
        self.line = line


class Attr:
    def __init__(self, key, raw, line):
        self.key, self.raw, self.line = key, raw.strip(), line

    def __repr__(self):
        return f"Attr({self.key}={self.raw!r})"


class Block:
    def __init__(self, type_, labels, items, raw, line):
        self.type, self.labels, self.items, self.raw, self.line = type_, labels, items, raw, line

    @property
    def attrs(self):
        return {i.key: i for i in self.items if isinstance(i, Attr)}

    @property
    def blocks(self):
        return [i for i in self.items if isinstance(i, Block)]

    def blocks_of(self, name):
        return [b for b in self.blocks if b.type == name]

    def __repr__(self):
        return f"Block({self.type} {self.labels})"


class _Parser:
    def __init__(self, text):
        self.t = text
        self.i = 0
        self.n = len(text)

    def line(self, pos=None):
        return self.t.count("\n", 0, self.i if pos is None else pos) + 1

    def ws(self):
        t = self.t
        while self.i < self.n:
            c = t[self.i]
            if c in " \t\r\n":
                self.i += 1
            elif c == "#" or t.startswith("//", self.i):
                j = t.find("\n", self.i)
                self.i = self.n if j < 0 else j + 1
            elif t.startswith("/*", self.i):
                j = t.find("*/", self.i + 2)
                if j < 0:
                    raise HCLError("unterminated /* comment", self.line())
                self.i = j + 2
            else:
                break

    def hspace(self):
        while self.i < self.n and self.t[self.i] in " \t\r":
            self.i += 1

    def body(self, nested):
        items = []
        while True:
            self.ws()
            if self.i >= self.n:
                if nested:
                    raise HCLError("missing closing brace", self.line())
                return items
            if self.t[self.i] == "}":
                if not nested:
                    raise HCLError("unexpected }", self.line())
                self.i += 1
                return items
            items.append(self.item())

    def item(self):
        start = self.i
        line = self.line()
        m = IDENT.match(self.t, self.i)
        if not m:
            raise HCLError(f"unexpected character {self.t[self.i]!r}", line)
        key = m.group(0)
        self.i = m.end()
        self.hspace()
        if self.i < self.n and self.t[self.i] == "=" and not self.t.startswith("==", self.i):
            self.i += 1
            raw = self.expr()
            return Attr(key, raw, line)
        labels = []
        while self.i < self.n:
            self.hspace()
            c = self.t[self.i] if self.i < self.n else ""
            if c == '"':
                s = self.i
                self.skip_string()
                labels.append(self.t[s + 1:self.i - 1])
            elif c and IDENT.match(self.t, self.i) and c != "{":
                m2 = IDENT.match(self.t, self.i)
                labels.append(m2.group(0))
                self.i = m2.end()
            else:
                break
        self.hspace()
        if self.i >= self.n or self.t[self.i] != "{":
            raise HCLError(f"expected '{{' after block header '{key}'", line)
        self.i += 1
        items = self.body(True)
        return Block(key, labels, items, self.t[start:self.i], line)

    def skip_string(self):
        """self.i is on the opening quote; leaves it just after the closing quote."""
        t = self.t
        self.i += 1
        while self.i < self.n:
            c = t[self.i]
            if c == "\\":
                self.i += 2
            elif c == '"':
                self.i += 1
                return
            elif t.startswith("${", self.i) or t.startswith("%{", self.i):
                self.i += 2
                depth = 1
                while self.i < self.n and depth:
                    d = t[self.i]
                    if d == '"':
                        self.skip_string()
                        continue
                    if d == "{":
                        depth += 1
                    elif d == "}":
                        depth -= 1
                    self.i += 1
            elif c == "\n":
                raise HCLError("unterminated string", self.line())
            else:
                self.i += 1
        raise HCLError("unterminated string", self.line())

    def expr(self):
        """Read an expression up to the end of the attribute; returns raw text."""
        t = self.t
        start = self.i
        depth = 0
        pending = None
        while self.i < self.n:
            c = t[self.i]
            if c == '"':
                self.skip_string()
                continue
            if t.startswith("<<", self.i) and depth >= 0:
                m = re.match(r"<<[-~]?([A-Za-z_][A-Za-z0-9_]*)", t[self.i:])
                if m:
                    pending = m.group(1)
                    self.i += m.end()
                    continue
            if c == "#" or t.startswith("//", self.i):
                if depth == 0:
                    break
                j = t.find("\n", self.i)
                self.i = self.n if j < 0 else j
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif c == "\n":
                if pending:
                    self.i += 1
                    while self.i < self.n:
                        j = t.find("\n", self.i)
                        j = self.n if j < 0 else j
                        if t[self.i:j].strip() == pending:
                            self.i = j
                            break
                        self.i = j + 1
                    pending = None
                    if depth == 0:
                        break
                    continue
                if depth == 0:
                    break
            self.i += 1
        return t[start:self.i]


def parse(text):
    """Parse HCL text into a list of Attr/Block items. Raises HCLError."""
    return _Parser(text).body(False)


# ----------------------------------------------------------------- values

def split_top(s, seps=(",", "\n")):
    """Split on separators that sit outside strings and brackets."""
    out, buf, depth, i = [], [], 0, 0
    while i < len(s):
        c = s[i]
        if c == '"':
            j = i + 1
            while j < len(s):
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == '"':
                    break
                if s.startswith("${", j):
                    d = 1
                    j += 2
                    while j < len(s) and d:
                        d += (s[j] == "{") - (s[j] == "}")
                        j += 1
                    continue
                j += 1
            buf.append(s[i:j + 1])
            i = j + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if depth == 0 and c in seps:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(c)
        i += 1
    out.append("".join(buf))
    return [x.strip() for x in out if x.strip()]


def unquote(raw):
    """Decode a plain "string" literal. Returns None when it uses interpolation."""
    if len(raw) < 2 or raw[0] != '"' or raw[-1] != '"':
        return None
    inner = raw[1:-1]
    if "${" in inner or "%{" in inner:
        return None
    try:
        return json.loads('"' + inner.replace("\n", "\\n") + '"')
    except ValueError:
        return inner.replace('\\"', '"')


def evaluate(raw):
    """Classify an expression.

    Returns one of:
      ("lit", python_value)            plain literal (str/int/float/bool/list/dict)
      ("ref", (type, name, attr))      a single resource/data reference
      ("refs", [(type, name, attr)])   a list of references
      ("raw", text)                    anything else, kept verbatim
    """
    raw = raw.strip()
    if raw in ("true", "false"):
        return ("lit", raw == "true")
    if NUMBER.match(raw):
        return ("lit", float(raw) if "." in raw else int(raw))
    s = unquote(raw)
    if s is not None:
        return ("lit", s)
    m = REF.match(raw)
    if m and not raw.startswith(("var.", "local.", "each.", "count.", "path.", "module.", "self.")):
        return ("ref", (m.group(1), m.group(2), m.group(3)))
    if raw.startswith("[") and raw.endswith("]"):
        parts = split_top(raw[1:-1])
        vals = [evaluate(p) for p in parts]
        if not vals:
            return ("lit", [])
        if all(v[0] == "lit" for v in vals):
            return ("lit", [v[1] for v in vals])
        if all(v[0] == "ref" for v in vals):
            return ("refs", [v[1] for v in vals])
    if raw.startswith("{") and raw.endswith("}"):
        d = {}
        for part in split_top(raw[1:-1]):
            km = re.match(r'^("(?:[^"\\]|\\.)*"|[A-Za-z_][A-Za-z0-9_\-]*)\s*[=:]\s*(.+)$', part, re.S)
            if not km:
                return ("raw", raw)
            k = km.group(1)
            k = unquote(k) if k.startswith('"') else k
            v = evaluate(km.group(2))
            if k is None or v[0] != "lit":
                return ("raw", raw)
            d[k] = v[1]
        return ("lit", d)
    return ("raw", raw)


# ----------------------------------------------------------------- writing

def quote(s):
    return json.dumps(s, ensure_ascii=False).replace("${", "$${").replace("%{", "%%{")


def literal(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return quote(v)
    if isinstance(v, list):
        return "[" + ", ".join(literal(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k if IDENT.fullmatch(k) else quote(k)} = {literal(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"cannot render {v!r}")


def align(lines):
    """Align '=' across consecutive single-line `key = value` lines (like terraform fmt). A heredoc value (<<EOT) stays in
    the group, and the group goes on after the heredoc's closing marker, as terraform fmt does."""
    out, i = [], 0
    pat = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_\-]*)\s=\s(.*)$")
    heredoc = re.compile(r"<<-?([A-Za-z_][A-Za-z0-9_]*)\s*$")
    while i < len(lines):
        m = pat.match(lines[i])
        if not m or lines[i].rstrip().endswith(("{", "[", "(")):
            out.append(lines[i])
            i += 1
            continue
        j = i
        group = []                       # (match, lines of a heredoc body including its closing marker)
        while j < len(lines):
            mm = pat.match(lines[j])
            if not mm or lines[j].rstrip().endswith(("{", "[", "(")):
                break
            if group and mm.group(1) != group[0][0].group(1):
                break
            body = []
            hd = heredoc.search(mm.group(3))
            if hd:
                k = j + 1
                while k < len(lines) and lines[k].strip() != hd.group(1):
                    k += 1
                if k >= len(lines):      # no closing marker: leave the rest as it is
                    break
                body = lines[j + 1:k + 1]
                j = k
            group.append((mm, body))
            j += 1
        if not group:
            out.append(lines[i])
            i += 1
            continue
        width = max(len(g.group(2)) for g, _ in group)
        for g, body in group:
            out.append(f"{g.group(1)}{g.group(2).ljust(width)} = {g.group(3)}")
            out.extend(body)
        i = j
    return out
