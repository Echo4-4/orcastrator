"""Loom's Docker project discovery and the Servers key-file upload. Run:  python3 -m unittest discover -s tests -v"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orca import loom, templates  # noqa: E402
from orca.server import serve  # noqa: E402

PEM = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----\n"


class DockerProjects(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        self._home = os.environ.get("HOME"), os.environ.get("USERPROFILE")
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(self.home)
        self._stacks = loom.compose_stacks
        loom.compose_stacks = lambda: None            # never talk to a real Docker

    def tearDown(self):
        loom.compose_stacks = self._stacks
        for k, v in zip(("HOME", "USERPROFILE"), self._home):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def mk(self, rel, *files):
        d = self.home / rel
        d.mkdir(parents=True, exist_ok=True)
        for f in files:
            (d / f).write_text("x")
        return d

    def test_finds_dockerfiles_and_compose_and_skips_junk(self):
        self.mk("work/api", "Dockerfile")
        self.mk("work/shop", "docker-compose.yml", "Dockerfile.dev")
        self.mk("work/node_modules/pkg", "Dockerfile")
        self.mk("work/.hidden", "Dockerfile")
        self.mk("work/plain", "README.md")
        r = loom.docker_projects({})
        names = {p["name"]: p for p in r["projects"]}
        self.assertEqual(set(names), {"api", "shop"})
        self.assertEqual(names["shop"]["kinds"], ["Compose", "Dockerfile"])
        self.assertFalse(names["api"]["repo"])
        self.assertFalse(r["docker"])

    def test_nested_files_roll_up_to_the_git_repo(self):
        root = self.mk("mono")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        self.mk("mono/services/web", "Dockerfile")
        self.mk("mono/services/db", "Dockerfile")
        ps = loom.docker_projects({})["projects"]
        self.assertEqual(len(ps), 1)
        self.assertEqual(ps[0]["path"], str(root))
        self.assertTrue(ps[0]["repo"])
        self.assertEqual(ps[0]["files"], ["services/db/Dockerfile", "services/web/Dockerfile"])

    def test_running_stack_is_listed_first_with_counts(self):
        a = self.mk("a", "docker-compose.yml")
        self.mk("b", "Dockerfile")
        loom.compose_stacks = lambda: {str(a): {"stack": "shop", "running": 2, "total": 3}}
        ps = loom.docker_projects({})["projects"]
        self.assertEqual([p["name"] for p in ps], ["a", "b"])
        self.assertEqual((ps[0]["stack"], ps[0]["running"], ps[0]["total"]), ("shop", 2, 3))

    def test_extra_roots(self):
        other = tempfile.TemporaryDirectory()
        try:
            (Path(other.name) / "Dockerfile").write_text("x")
            ps = loom.docker_projects({"roots": [other.name]})["projects"]
            self.assertEqual([p["path"] for p in ps], [str(Path(other.name))])
        finally:
            other.cleanup()


class KeyUpload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name) / "data")
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        g = templates.build("web-server", "Demo", "aws")
        cls.pid = cls.app.store.create("Demo", g)[("project")]["id"]
        cls.name = next(n["name"] for n in g["nodes"] if n["type"] == "aws_instance")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.tmp.cleanup()

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/servers/{self.pid}/{self.name}/{path}",
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Orca-Token": self.app.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_upload_saves_private_copy_and_uses_it(self):
        code, d = self.post("key-upload", {"filename": "my-key.pem", "content": PEM})
        self.assertEqual(code, 200)
        key = Path(d["server"]["key"])
        self.assertTrue(key.is_file())
        self.assertEqual(key.read_text(), PEM)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(key.parent.stat().st_mode), 0o700)
        self.assertTrue(d["server"]["key_uploaded"])
        # replaced, not duplicated, on a second upload
        self.assertEqual(self.post("key-upload", {"filename": "k2.pem", "content": PEM})[0], 200)

    def test_rejects_bad_files(self):
        for content, word in [("", "empty"), ("ssh-ed25519 AAAA user@host", "public"),
                              ("hello world", "private key"),
                              ("-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\nx\n-----END RSA PRIVATE KEY-----", "passphrase"),
                              ("-----BEGIN OPENSSH PRIVATE KEY-----\n" + "A" * 70000 + "\n-----END OPENSSH PRIVATE KEY-----", "too big")]:
            code, d = self.post("key-upload", {"filename": "x.pem", "content": content})
            self.assertEqual(code, 400, content[:30])
            self.assertIn(word, d["error"])

    def test_forget_removes_copy_and_clears_setting(self):
        code, d = self.post("key-upload", {"filename": "a.pem", "content": PEM})
        key = Path(d["server"]["key"])
        code, d = self.post("key-forget", {})
        self.assertEqual(code, 200)
        self.assertFalse(key.exists())
        self.assertEqual(d["server"]["key"], "")
        self.assertFalse(d["server"]["key_uploaded"])


class TrustHost(unittest.TestCase):
    """Add to Orca adds the server's host key to ~/.ssh/known_hosts so Orca's terminal-less ssh does not stall."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        (t / "bin").mkdir()
        (t / "bin" / "ssh-keyscan").write_text('#!/bin/sh\nif [ "$FAKE_SCAN" = none ]; then exit 0; fi\necho "|1|abc= ssh-ed25519 AAAAfake"\n')
        (t / "bin" / "ssh-keygen").write_text('#!/bin/sh\ngrep -q "^|1|abc=" "$4" 2>/dev/null && echo found\nexit 0\n')
        for f in (t / "bin").iterdir():
            f.chmod(0o755)
        self.env = {k: os.environ.get(k) for k in ("HOME", "PATH", "FAKE_SCAN")}
        os.environ["HOME"] = str(t / "home")
        os.environ["PATH"] = f"{t / 'bin'}:{self.env['PATH']}"
        os.environ.pop("FAKE_SCAN", None)
        from orca.servers import Servers
        self.srv = Servers.__new__(Servers)
        self.kh = t / "home" / ".ssh" / "known_hosts"

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def test_adds_key_once(self):
        self.assertIn("known_hosts", self.srv._trust_host("203.0.113.9"))
        self.assertEqual(self.kh.read_text().count("ssh-ed25519"), 1)
        self.assertEqual(self.srv._trust_host("203.0.113.9"), "")        # already trusted: nothing added
        self.assertEqual(self.kh.read_text().count("ssh-ed25519"), 1)

    def test_unreachable_server_gives_manual_step(self):
        os.environ["FAKE_SCAN"] = "none"
        self.assertIn("ssh 203.0.113.9", self.srv._trust_host("203.0.113.9"))
        self.assertFalse(self.kh.exists())


if __name__ == "__main__":
    unittest.main()
