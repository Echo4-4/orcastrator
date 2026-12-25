"""Loom inside Orcastrator (Phase 1): the copied core, its version record, Orcastrator's own GitHub login settings,
the /api/loom/* routing of the new Loom features, and the Loom page wiring.
Run:  python3 -m unittest discover -s tests -v"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orca import loom  # noqa: E402
from orca import loom_core as core  # noqa: E402
from orca.server import serve  # noqa: E402

FAKE_ACCESS = "ghu_" + "Q" * 36          # fake tokens: must never come back in a response or reach a file
FAKE_REFRESH = "ghr_" + "R" * 76


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                               "GIT_COMMITTER_EMAIL": "t@t"}).stdout


class FakeKeyring:
    def __init__(self):
        self.d = {}

    def get_password(self, s, u):
        return self.d.get((s, u))

    def set_password(self, s, u, v):
        self.d[(s, u)] = v

    def delete_password(self, s, u):
        self.d.pop((s, u), None)


class CoreCopy(unittest.TestCase):
    """orca/loom_core.py is Loom's file, unchanged, and orca/loom_core.json says which Loom it came from."""

    def setUp(self):
        self.meta = json.loads((ROOT / "orca" / "loom_core.json").read_text())

    def test_version_record_matches_the_files(self):
        self.assertEqual(self.meta["core_version"], core.CORE_VERSION)
        self.assertRegex(self.meta["core_version"], r"^\d+\.\d+\.\d+$")
        self.assertRegex(self.meta["loom_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(self.meta["sha256"], hashlib.sha256((ROOT / "orca" / "loom_core.py").read_bytes()).hexdigest(),
                         "orca/loom_core.py was edited by hand: change Loom and run tools/update_loom_core.py instead")
        self.assertEqual(self.meta["page_sha256"], hashlib.sha256((ROOT / "static" / "loom" / "index.html").read_bytes()).hexdigest(),
                         "static/loom/index.html was edited by hand: run tools/update_loom_core.py instead")

    def test_core_is_standard_library_only(self):
        src = (ROOT / "orca" / "loom_core.py").read_text()
        for bad in ("fastapi", "pydantic", "uvicorn", "starlette"):
            self.assertNotRegex(src, rf"(?m)^\s*(import|from)\s+{bad}\b")
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'orca'); import loom_core; "
                            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('fastapi','pydantic','uvicorn')))"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr)

    def test_update_script_check_mode(self):
        r = subprocess.run([sys.executable, "tools/update_loom_core.py", "--help"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--check", r.stdout)

    def test_update_script_copies_core_and_page(self):
        """Run the script against a fake Loom checkout, writing into a copy of the project."""
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            proj = t / "orca-copy"
            for rel in ("tools/update_loom_core.py", "orca/loom_core.json"):
                (proj / rel).parent.mkdir(parents=True, exist_ok=True)
                (proj / rel).write_bytes((ROOT / rel).read_bytes())
            src = t / "loom"
            src.mkdir()
            (src / "loom_core.py").write_text('CORE_VERSION = "9.8.7"\n')
            (src / "index.html").write_text("<html><head><title>Loom</title></head><body>\n<script>\nconst $=s=>document.querySelector(s)\n</script>\n</body></html>")
            git(src, "init", "-q"); git(src, "add", "-A"); git(src, "commit", "-qm", "x")
            r = subprocess.run([sys.executable, str(proj / "tools/update_loom_core.py"), str(src)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            meta = json.loads((proj / "orca/loom_core.json").read_text())
            self.assertEqual(meta["core_version"], "9.8.7")
            page = (proj / "static/loom/index.html").read_text()
            for tag in ("/static/loom/orca.css", "/static/loom/orca-pre.js", "/static/loom/orca.js", 'name="referrer" content="no-referrer"'):
                self.assertIn(tag, page)
            self.assertLess(page.index("orca-pre.js"), page.index("const $=s=>"), "the API bridge must load before Loom's script")
            self.assertGreater(page.index("/static/loom/orca.js"), page.index("const $=s=>"))
            r = subprocess.run([sys.executable, str(proj / "tools/update_loom_core.py"), str(src), "--check"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            (src / "loom_core.py").write_text('CORE_VERSION = "9.8.8"\n')
            r = subprocess.run([sys.executable, str(proj / "tools/update_loom_core.py"), str(src), "--check"], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0, "--check must fail when the copy is out of date")


class LoginSettings(unittest.TestCase):
    """Orcastrator's GitHub login: Loom's GitHub App by default, its own keychain entry, no client secret."""

    def test_defaults(self):
        self.assertEqual(loom.GITHUB_CLIENT_ID, "Iv23liKZ8eyQVXIi3l0g")
        self.assertEqual(loom.GITHUB_APP_SLUG, "loom-by-echo404")
        self.assertEqual(core.KEYRING_SERVICE, "orcastrator-github")
        self.assertEqual(core.CLIENT_ID_ENV, "ORCA_GITHUB_CLIENT_ID")
        self.assertEqual(core.APP_NAME, "orcastrator")

    def test_env_overrides(self):
        code = ("import sys; sys.path.insert(0, '.'); from orca import loom; from orca import loom_core as c; "
                "print(loom.GITHUB_CLIENT_ID, loom.GITHUB_APP_SLUG, c.GH_LOGIN.client_id, c.GH_LOGIN.app_slug)")
        env = {**os.environ, "ORCA_GITHUB_CLIENT_ID": "Iv23liTEST", "ORCA_GITHUB_APP_SLUG": "my-company-app",
               "LOOM_GITHUB_CLIENT_ID": "ignored", "LOOM_GITHUB_APP_SLUG": "ignored"}
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout.split(), ["Iv23liTEST", "my-company-app", "Iv23liTEST", "my-company-app"], r.stderr)

    def test_no_client_secret_anywhere(self):
        for rel in ("orca/loom.py", "orca/loom_core.py", "orca/server.py"):
            src = (ROOT / rel).read_text().lower()
            self.assertNotIn("client_secret", src, rel)

    def test_keychain_entry_is_separate_from_loom(self):
        kr = FakeKeyring()
        store = core.KeyringStore(kr)
        store.set(json.dumps({"login": "x"}))
        self.assertEqual(list(kr.d), [("orcastrator-github", "github-login")])
        self.assertIsNone(kr.get_password("loom", "github-login"))

    def test_without_keyring_the_login_stays_in_memory(self):
        store = core.make_store()
        if store.kind == "memory":                    # no keyring package (as here): memory only, with a note naming Orcastrator
            self.assertIn("Orcastrator", store.note)
        self.assertIn("Orcastrator", core.no_keychain_note())


class LoomPlatformApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = Path(cls.tmp.name) / "data"
        cls.httpd, cls.app = serve("127.0.0.1", 0, cls.data)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.tmp.cleanup()

    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); t = Path(self.t.name)
        loom.BAK = t / "backups"
        self.repo = t / "repo"; self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        git(self.repo, "config", "user.email", "t@t"); git(self.repo, "config", "user.name", "t")
        (self.repo / "a.txt").write_text("one\n")
        git(self.repo, "add", "-A"); git(self.repo, "commit", "-m", "first")
        self.saved_login = core.GH_LOGIN

    def tearDown(self):
        core.GH_LOGIN = self.saved_login
        self.t.cleanup()

    def call(self, method, name, body=None, token=True):
        h = {"Content-Type": "application/json"}
        if token:
            h["X-Orca-Token"] = self.app.token
        data = None if method == "GET" else json.dumps(body or {}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/loom/{name}", data, h, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def fake_login(self, connected):
        """A GitHubLogin that never talks to GitHub, with an in-memory store."""
        def post(url, fields):
            if url == core.LOGIN_DEVICE_URL:
                self.assertNotIn("client_secret", fields)
                self.assertEqual(fields.get("client_id"), loom.GITHUB_CLIENT_ID)
                return {"device_code": "dev_x", "user_code": "ABCD-EFGH", "verification_uri": "https://github.com/login/device",
                        "expires_in": 900, "interval": 1}
            return {"access_token": FAKE_ACCESS, "expires_in": 28800, "refresh_token": FAKE_REFRESH, "refresh_token_expires_in": 15897600}

        def api(path, tok):
            return {"login": "octo", "name": "Octo Cat", "avatar_url": "", "id": 1} if path == "/user" else {"installations": []}
        now = [1000.0]                                    # a fake clock: polling never waits for GitHub's interval
        g = core.GitHubLogin(loom.GITHUB_CLIENT_ID, loom.GITHUB_APP_SLUG, store=core.MemoryStore("memory only"), post=post, api=api,
                             clock=lambda: now.__setitem__(0, now[0] + 5) or now[0])
        core.GH_LOGIN = g
        if connected:
            g.start(); g.poll()
        return g

    def test_token_required(self):
        self.assertEqual(self.call("GET", "settings", token=False)[0], 403)
        self.assertEqual(self.call("POST", "sync", {"path": str(self.repo)}, token=False)[0], 403)

    def test_unknown_and_wrong_method(self):
        self.assertEqual(self.call("POST", "nope_nothing")[0], 404)
        self.assertEqual(self.call("POST", "settings")[0], 405)

    def test_every_route_is_reachable(self):
        """Every Loom route answers through /api/loom/* (bad input gives 400, never 404 or 500)."""
        for method, name, _ in loom.ROUTES:
            if name in ("gh/login/start", "gh/login/poll", "gh/login/logout", "clone", "browse", "docker_projects") or method == "PUT":
                continue
            code, _ = self.call(method, name, {} if method == "POST" else None)
            self.assertIn(code, (200, 400, 409), f"{method} {name} -> {code}")

    def test_settings_are_saved_in_orcastrators_data_folder(self):
        code, s = self.call("GET", "settings")
        self.assertEqual(code, 200)
        code, _ = self.call("PUT", "settings", {"version": 1, "appearance": {"density": "compact"}, "github_token": "ghp_" + "z" * 36})
        self.assertEqual(code, 200)
        f = self.data / "loom-settings.json"
        self.assertTrue(f.is_file())
        text = f.read_text()
        self.assertIn("compact", text)
        self.assertNotIn("ghp_", text, "tokens must never be written to the settings file")

    def test_login_flow_never_returns_tokens(self):
        g = self.fake_login(connected=False)
        code, st = self.call("GET", "gh/login/status")
        self.assertEqual(code, 200)
        self.assertFalse(st["connected"])
        self.assertEqual(st["app_slug"], "loom-by-echo404")
        code, start = self.call("POST", "gh/login/start")
        self.assertEqual((code, start["user_code"]), (200, "ABCD-EFGH"))
        self.assertNotIn("dev_x", json.dumps(start), "the device code stays on the server")
        code, poll = self.call("POST", "gh/login/poll")
        self.assertEqual(code, 200)
        code, st = self.call("GET", "gh/login/status")
        self.assertTrue(st["connected"])
        self.assertEqual(st["login"], "octo")
        for body in (start, poll, st):
            self.assertNotIn(FAKE_ACCESS, json.dumps(body)); self.assertNotIn(FAKE_REFRESH, json.dumps(body))
        self.assertEqual(g.access_token(), FAKE_ACCESS)
        code, out = self.call("POST", "gh/login/logout")
        self.assertEqual(code, 200)
        self.assertFalse(self.call("GET", "gh/login/status")[1]["connected"])

    def test_no_token_in_settings_or_logs_after_login(self):
        self.fake_login(connected=True)
        self.assertEqual(self.call("PUT", "settings", {"version": 1, "appearance": {"size": 14}})[0], 200)
        self.assertNotIn(FAKE_ACCESS, (self.data / "loom-settings.json").read_text())
        self.assertNotIn(FAKE_ACCESS, json.dumps(self.call("GET", "settings")[1]))

    def test_sync_without_upstream_explains(self):
        code, r = self.call("POST", "sync", {"path": str(self.repo)})
        self.assertIn(code, (200, 400))
        self.assertIn("remote", json.dumps(r).lower())

    def test_secret_scan_blocks_a_commit(self):
        key = "AKIA" + "ABCDEFGHIJKLMNOP"
        (self.repo / "cfg.py").write_text(f'aws_key = "{key}"\n')
        self.call("POST", "run", {"path": str(self.repo), "action": "add", "args": {"file": "cfg.py"}})
        git(self.repo, "add", "cfg.py")
        code, scan = self.call("POST", "secret_scan", {"path": str(self.repo)})
        self.assertEqual(code, 200)
        self.assertTrue(scan["findings"])
        self.assertNotIn(key, json.dumps(scan), "findings show a masked preview, never the secret")
        code, r = self.call("POST", "run", {"path": str(self.repo), "action": "commit", "args": {"message": "add key"}})
        self.assertEqual(code, 200)
        self.assertNotEqual(r["exit_code"], 0)
        self.assertIn("secret", r["stderr"].lower())
        self.assertNotIn(key, json.dumps(r))
        self.assertEqual(git(self.repo, "log", "--oneline").count("\n"), 1, "nothing was committed")

    def test_new_history_features(self):
        (self.repo / "a.txt").write_text("one\ntwo\n")
        git(self.repo, "commit", "-qam", "second")
        code, b = self.call("POST", "blame", {"path": str(self.repo), "file": "a.txt"})
        self.assertEqual(code, 200, b)
        code, h = self.call("POST", "file_history", {"path": str(self.repo), "file": "a.txt"})
        self.assertEqual(code, 200, h)
        self.assertIn("second", json.dumps(h))
        code, t = self.call("POST", "tags", {"path": str(self.repo)})
        self.assertEqual(code, 200, t)
        code, br = self.call("POST", "branches_info", {"path": str(self.repo)})
        self.assertEqual(code, 200, br)
        code, plan = self.call("POST", "rebase_plan", {"path": str(self.repo), "base": "HEAD~1"})
        self.assertEqual(code, 200, plan)
        code, ci = self.call("GET", "ci/templates")
        self.assertEqual(code, 200)
        self.assertTrue(ci)

    def test_docker_projects_still_there(self):
        saved = loom.compose_stacks
        loom.compose_stacks = lambda: None
        try:
            code, r = self.call("POST", "docker_projects", {})
        finally:
            loom.compose_stacks = saved
        self.assertEqual(code, 200)
        self.assertIn("projects", r)


class LoomPage(unittest.TestCase):
    """The Loom page and its bridge are served, keep Orcastrator's theme only, and never put the token in an address."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name) / "data")
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.tmp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
            return r.read().decode()

    def test_page_and_bridge_are_served(self):
        page = self.get("/static/loom/index.html")
        self.assertIn("<title>Loom · Orcastrator</title>", page)
        self.assertNotIn(self.app.token, page, "the Loom page itself holds no token")
        for f in ("orca-pre.js", "orca.js", "orca.css"):
            self.assertTrue(self.get("/static/loom/" + f))

    def test_bridge_uses_orcastrator_token_and_api(self):
        pre = (ROOT / "static/loom/orca-pre.js").read_text()
        self.assertIn('"/api/loom/"', pre)
        self.assertIn("X-Orca-Token", pre)
        host = (ROOT / "static/loom.js").read_text()
        self.assertNotRegex(host, r"\?token=", "the token must not be put in the frame's address")

    def test_orcastrator_theme_only(self):
        js = (ROOT / "static/loom/orca.js").read_text()
        self.assertIn("delete THEMES[k]", js)
        self.assertIn("THEMES.orca", js)
        self.assertIn("modes: { dark:", js)
        self.assertIn("light:", js)
        css = (ROOT / "static/loom/orca.css").read_text()
        self.assertRegex(css, r"#theme,\s*#mode\s*\{\s*display:\s*none")

    def test_login_note(self):
        js = (ROOT / "static/loom/orca.js").read_text()
        self.assertIn("GitHub will show the name “Loom by Echo404”", js)
        self.assertIn("orcastrator-github", js)

    def test_router_knows_all_loom_tabs(self):
        host = (ROOT / "static/loom.js").read_text()
        tabs = re.search(r"LOOM_TABS = \[([^\]]+)\]", host).group(1)
        for t in ("diff", "graph", "sync", "pr", "rebase", "workspace", "actions", "issues", "releases", "history", "stashes"):
            self.assertIn(f'"{t}"', tabs)
            self.assertIn(f'data-t="{t}"', self.get("/static/loom/index.html"))
        self.assertIn("LOOM_TABS.includes", (ROOT / "static/router.js").read_text())
        for t in ("actions", "pr", "stashes"):
            self.assertIn("<title>Orcastrator</title>", self.get("/loom/" + t))


if __name__ == "__main__":
    unittest.main()
