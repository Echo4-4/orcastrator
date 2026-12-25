#!/usr/bin/env python3
"""Orcastrator: draw your cloud, get real Terraform.

    python orcastrator.py              # http://127.0.0.1:8420
    python orcastrator.py --port 9000 --no-browser
"""
import argparse
import os
import signal
import sys
import threading
import webbrowser

from orca import __version__
from orca.server import serve

# Orca logo as a pixel grid: W = white, P = purple, E = eye, . = transparent.
# Each terminal cell holds a 2x2 block of pixels, drawn with quadrant characters.
LOGO = [
    "..........................................PPPPPPPPPPPPPPPPPPPPPPPPWWWW....................",
    "..................................PPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWW..............",
    ".............................PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWW..........",
    ".........................PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWW.......",
    "......................PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW....",
    "...................PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW..",
    ".................PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWPEEEEEPWWWWWWWWWWWWWWWWWWWWWW.",
    "...............PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWPEEEEEEEWWWWWWWWWWWWWW........W",
    ".............PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWEEEEEEEWWWWWWWWW..............",
    "...........PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWPPPPWWWWWWWWW................",
    "..........PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWW.................",
    "........PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWW...................",
    ".......PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWW....................",
    ".....PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWW.....................",
    "....PPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW......................",
    "...PPPPPPPPPPPPPPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW........................",
    "..PPPPPPPPPPPPPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW..........................",
    ".PPPWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW............................",
    "...WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW...............................",
    "......WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW..................................",
    "...........WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW.......................................",
    "..................WWWWWWWWWWWWWWWWWWWWWWWWWWW.............................................",
    "......................................WWWWWWWWWWWWWWWW....................................",
    ".....................................WWWWWWWWWWWWWWWW.....................................",
    "......................................WWWWWWWWWWWWWW......................................",
    "........................................WWWWWWWWWWWW......................................",
    "..........................................WWWWWWWWWW......................................",
    ".............................................WWWWWWW......................................",
    "................................................WWWW......................................",
    "..........................................................................................",
]
PALETTE = {  # (truecolor RGB, 256-color fallback)
    "W": ((241, 242, 248), 255),
    "P": ((139, 108, 255), 99),
    "E": ((21, 17, 43), 234),
}
# quadrant glyphs indexed by mask: 1 = top-left, 2 = top-right, 4 = bottom-left, 8 = bottom-right
QUAD = " \u2598\u259d\u2580\u2596\u258c\u259e\u259b\u2597\u259a\u2590\u259c\u2584\u2599\u259f\u2588"


def _color_mode():
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return None
    if (sys.stdout.encoding or "").lower().replace("-", "") not in ("utf8", "utf8sig"):
        return None
    return "true" if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit") else "256"


def _paint(code, fg=False, mode="true"):
    rgb, c256 = PALETTE[code]
    if mode == "true":
        return "\x1b[%d;2;%d;%d;%dm" % ((38 if fg else 48, *rgb))
    return "\x1b[%d;5;%dm" % (38 if fg else 48, c256)


def _cell(px, mode):
    """Render one 2x2 block (tl, tr, bl, br) as a single colored character."""
    counts = {}
    for c in px:
        counts[c] = counts.get(c, 0) + 1
    if len(counts) == 1 and "." in counts:
        return " "
    solid = sorted((c for c in counts if c != "."), key=lambda c: -counts[c])
    fg = solid[0]
    bg = solid[1] if len(solid) > 1 else None  # None = the terminal's own background
    mask = sum(1 << i for i, c in enumerate(px) if c == fg or (c not in (fg, bg) and c != "."))
    if bg is None:
        return _paint(fg, True, mode) + QUAD[mask] + "\x1b[0m"
    return _paint(fg, True, mode) + _paint(bg, False, mode) + QUAD[mask] + "\x1b[0m"


def banner():
    """Print the Orcastrator logo (pretty on a color terminal, plain text otherwise)."""
    mode = _color_mode()
    if not mode:
        print("\nOrcastrator  by Echo404\n")
        return
    if os.name == "nt":
        os.system("")  # turns on ANSI escapes in the Windows console
    out = []
    for y in range(0, len(LOGO), 2):
        top, bot = LOGO[y], LOGO[y + 1]
        line = "".join(_cell((top[x], top[x + 1], bot[x], bot[x + 1]), mode) for x in range(0, len(top), 2))
        out.append("  " + line.rstrip())
    print("\n" + "\n".join(out))
    print(f"  \x1b[1mOrcastrator\x1b[0m {__version__}  \x1b[2mby Echo404\x1b[0m\n")


def main():
    ap = argparse.ArgumentParser(description="Orcastrator, local visual infrastructure builder")
    ap.add_argument("--host", default="127.0.0.1", help="interface to bind (default: loopback only)")
    ap.add_argument("--port", type=int, default=8420)
    ap.add_argument("--data-dir", default="~/.orcastrator", help="where projects are stored")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--version", action="version", version=f"Orcastrator {__version__}")
    a = ap.parse_args()
    banner()
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print("Refusing to bind a non-loopback address: Orcastrator can run terraform apply, so it stays local.", file=sys.stderr)
        sys.exit(2)
    try:
        httpd, app = serve(a.host, a.port, a.data_dir)
    except OSError as e:
        print(f"Could not listen on {a.host}:{a.port} ({e}). Try --port.", file=sys.stderr)
        sys.exit(1)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so the Orca child process is stopped too
    url = f"http://{a.host}:{a.port}/"
    print(f"Orcastrator is up at {url}\nProjects: {app.store.root}\nCtrl+C to stop.")
    if not a.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        app.panel.stop()


if __name__ == "__main__":
    main()
