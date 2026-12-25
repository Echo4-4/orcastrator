"""Backend tests for the built-in Loom. Run:  python3 -m unittest discover -s tests -v"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orca import loom  # noqa: E402
from orca.server import serve  # noqa: E402


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                                "GIT_COMMITTER_EMAIL": "t@t"}).stdout


class LoomApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name) / "data")
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.tmp.cleanup()

    def setUp(self):                      # a fresh repo and "other" folder for every test
        self.t = tempfile.TemporaryDirectory(); t = Path(self.t.name)
        loom.BAK = t / "backups"          # never touch the real ~/.loom-backups
        self.repo, self.other = t / "repo", t / "other"
        self.repo.mkdir(); self.other.mkdir()
        git(self.repo, "init", "-b", "main")
        git(self.repo, "config", "user.email", "t@t"); git(self.repo, "config", "user.name", "t")
        (self.repo / "a.txt").write_text("one\ntwo\nthree\n")
        (self.repo / ".gitignore").write_text("junk/\n")
        git(self.repo, "add", "-A"); git(self.repo, "commit", "-m", "first")

    def tearDown(self):
        self.t.cleanup()

    def call(self, name, body, token=True, host=None):
        h = {"Content-Type": "application/json"}
        if token:
            h["X-Orca-Token"] = self.app.token
        if host:
            h["Host"] = host
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/loom/{name}", json.dumps(body).encode(), h)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def run_(self, action, **args):
        code, d = self.call("run", {"path": str(self.repo), "action": action, "args": args})
        self.assertEqual(code, 200, d)
        return d

    # ---- security ----
    def test_token_and_host_required(self):
        self.assertEqual(self.call("run", {"path": str(self.repo), "action": "status"}, token=False)[0], 403)
        self.assertEqual(self.call("run", {"path": str(self.repo), "action": "status"}, host="evil.com")[0], 403)

    def test_bad_input_is_400_not_500(self):
        for body in ({"path": "/nope/nope", "action": "status"}, {"path": str(self.repo), "action": "bogus"},
                     {"path": str(self.repo), "action": "commit", "args": {"message": "  "}},
                     {"path": str(self.repo), "action": "raw", "args": {"cmd": "--version"}},
                     {"path": str(self.repo), "action": "raw", "args": {"cmd": "log 'unterminated"}},
                     {"path": str(self.repo), "action": "switch", "args": {"branch": "-evil"}}, {}):
            code, d = self.call("run", body)
            self.assertEqual(code, 400, body); self.assertIn("error", d)

    # ---- git ----
    def test_status_branch_log_flow(self):
        self.assertIn("## main", self.run_("status")["stdout"])
        (self.repo / "b.txt").write_text("hi\n")
        self.assertIn("?? b.txt", self.run_("status")["stdout"])
        self.assertEqual(self.run_("add", file="b.txt")["exit_code"], 0)
        self.assertIn("A  b.txt", self.run_("status")["stdout"])
        self.assertEqual(self.run_("unstage", file="b.txt")["exit_code"], 0)
        self.run_("add", file="b.txt")
        self.assertEqual(self.run_("commit", message="add b")["exit_code"], 0)
        gl = self.run_("graphlog")["stdout"].split("\n")[0].split("\x1f")
        self.assertEqual(len(gl), 6); self.assertEqual(gl[3], "add b")
        self.assertEqual(self.run_("new_branch", branch="feat")["exit_code"], 0)
        self.assertIn("*|feat", self.run_("branches")["stdout"].replace("\n", "|"))
        self.assertIn(" |main", self.run_("branches")["stdout"].replace("\n", "|"))
        self.assertEqual(self.run_("switch", branch="main")["exit_code"], 0)
        self.assertIn("add b", self.run_("raw", cmd="git log --oneline -3")["stdout"])
        self.assertEqual(sorted(self.run_("ls")["stdout"].split("\0")[:-1]), [".gitignore", "a.txt", "b.txt"])
        self.assertIn("commit: add b", self.run_("reflog")["stdout"])

    def test_set_remote_and_token_redaction(self):
        self.assertEqual(self.call("run", {"path": str(self.repo), "action": "set_remote", "args": {"url": "ftp://x"}})[0], 400)
        d = self.run_("set_remote", url="https://github.com/o/r.git")
        self.assertEqual(d["exit_code"], 0)
        self.assertIn("github.com/o/r", self.run_("origin")["stdout"])
        # push_https to a closed local port: command output must never echo the token
        d = self.run_("set_remote", url="https://127.0.0.1:1/x.git")
        d = self.run_("push_https", token="SECRET-TOKEN-123", upstream=True, branch="main")
        self.assertNotIn("SECRET-TOKEN-123", json.dumps(d))
        self.assertNotIn("SECRET-TOKEN-123", (self.repo / ".git" / "config").read_text())

    # ---- file viewer ----
    def test_file_viewer_and_traversal(self):
        code, d = self.call("file", {"path": str(self.repo), "file": "a.txt"})
        self.assertEqual((code, d["kind"]), (200, "text")); self.assertIn("two", d["text"])
        (self.repo / "p.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        self.assertEqual(self.call("file", {"path": str(self.repo), "file": "p.png"})[1]["kind"], "image")
        (self.repo / "bin.dat").write_bytes(b"ab\0cd")
        self.assertEqual(self.call("file", {"path": str(self.repo), "file": "bin.dat"})[1]["kind"], "binary")
        self.assertEqual(self.call("file", {"path": str(self.repo), "file": "../other/x"})[0], 400)
        self.assertEqual(self.call("file", {"path": str(self.repo), "file": "/etc/passwd"})[0], 400)
        self.assertEqual(self.call("file", {"path": str(self.repo), "file": "missing.txt"})[0], 404)   # Loom: not found
        self.assertEqual(self.call("file", {"path": "", "file": "a.txt"})[0], 400)

    # ---- browse ----
    def test_browse(self):
        (self.repo / "sub").mkdir(exist_ok=True); (self.repo / ".hid").mkdir(exist_ok=True)
        code, d = self.call("browse", {"path": str(self.repo), "files": True})
        self.assertEqual(code, 200); self.assertTrue(d["git"])
        self.assertIn("sub", [x["n"] for x in d["dirs"]]); self.assertNotIn(".hid", [x["n"] for x in d["dirs"]])
        self.assertIn("a.txt", [x["n"] for x in d["files"]])
        self.assertIn(".hid", [x["n"] for x in self.call("browse", {"path": str(self.repo), "hidden": True})[1]["dirs"]])
        self.assertEqual(self.call("browse", {"path": str(self.repo / "a.txt")})[1]["path"], str(self.repo))  # file -> its folder
        self.assertEqual(self.call("browse", {"path": ""})[1]["path"], str(Path.home().resolve()))

    # ---- GitHub (network mocked) ----
    def test_github_parsing_and_calls(self):
        calls = []

        def fake(path, token):
            calls.append((path, token))
            if path.endswith("/o/r"):
                return {"full_name": "o/r", "default_branch": "dev", "description": "d"}
            if "/git/trees/" in path:
                return {"truncated": False, "tree": [{"type": "blob", "path": "x/y.py", "size": 3, "sha": "a" * 40},
                                                     {"type": "tree", "path": "x", "sha": "b" * 40}]}
            if "/commits" in path:
                return [{"sha": "c" * 40, "parents": [], "commit": {"message": "m\nbody", "author": {"name": "n", "date": "2020-01-01T00:00:00Z"}}}]
            if "/branches" in path:
                return [{"name": "dev", "commit": {"sha": "c" * 40}}]
            if "/tags" in path:
                return [{"name": "v1", "commit": {"sha": "c" * 40}}]
            if "/blobs/" in path:
                import base64
                return {"content": base64.b64encode(b"print(1)\n").decode()}
        real, loom.gh = loom.gh, fake
        try:
            for u in ("https://github.com/o/r", "github.com/o/r.git", "git@github.com:o/r.git", "o/r", "https://github.com/o/r/tree/dev"):
                code, d = self.call("remote", {"url": u, "token": "tk"})
                self.assertEqual(code, 200, u)
                self.assertEqual((d["repo"], d["branch"], d["files"]), ("o/r", "dev", [{"p": "x/y.py", "s": 3, "h": "a" * 40}]))
            self.assertEqual(self.call("remote", {"url": "not a repo link!!"})[0], 400)
            code, d = self.call("remote_graph", {"repo": "o/r", "branch": "dev"})
            self.assertEqual(d["commits"][0]["d"], "HEAD -> dev, tag: v1"); self.assertEqual(d["commits"][0]["s"], "m")
            for bad in ("../etc", "./x", "a/..", "..//x"):
                self.assertEqual(self.call("remote_graph", {"repo": bad, "branch": "x"})[0], 400, bad)
            self.assertEqual(self.call("remote", {"url": "../etc"})[0], 400)
            self.assertEqual(self.call("remote", {"url": "https://github.com/../etc"})[0], 400)
            code, d = self.call("remote_file", {"repo": "o/r", "sha": "a" * 40, "name": "y.py", "size": 9})
            self.assertEqual((d["kind"], d["text"]), ("text", "print(1)\n"))
            self.assertEqual(self.call("remote_file", {"repo": "o/r", "sha": "zz", "name": "y"})[0], 400)
            self.assertTrue(any(t == "tk" for _, t in calls))
        finally:
            loom.gh = real

    # ---- compare / merge ----
    def setup_compare(self):
        for f in self.other.glob("*"):
            f.unlink() if f.is_file() else None
        (self.other / "a.txt").write_text("one\nTWO\nthree\nfour\n")
        (self.other / "new.txt").write_text("only other\n")
        (self.other / "same.txt").write_text("same\n"); (self.repo / "same.txt").write_text("same\n")
        (self.repo / "mine.txt").write_text("only mine\n")
        (self.other / "junk").mkdir(exist_ok=True); (self.other / "junk" / "x").write_text("ignored by repo")

    def cmp(self, **kw):
        code, d = self.call("compare", {"path": str(self.repo), "other": str(self.other), **kw})
        self.assertEqual(code, 200, d); return d

    def test_compare_take_join_merge_delete_and_backup(self):
        self.setup_compare()
        d = self.cmp()
        self.assertEqual([x["p"] for x in d["changed"]], ["a.txt"])
        self.assertIn("new.txt", [x["p"] for x in d["only_b"]]); self.assertIn("mine.txt", [x["p"] for x in d["only_a"]])
        self.assertNotIn("junk/x", [x["p"] for x in d["only_b"]])      # repo's gitignore applies
        self.assertGreaterEqual(d["same"], 1)
        # other == repo, nested folders are refused
        self.assertEqual(self.call("compare", {"path": str(self.repo), "other": str(self.repo)})[0], 400)
        self.assertEqual(self.call("compare", {"path": str(self.repo), "other": str(self.repo / "sub")})[0], 400)
        self.assertEqual(self.call("compare", {"path": str(self.repo), "other": ""})[0], 400)
        # line-by-line review data
        code, f = self.call("compare_file", {"path": str(self.repo), "other": str(self.other), "rel": "a.txt"})
        self.assertEqual(f["kind"], "text"); self.assertTrue(any(o[0] != "equal" for o in f["ops"]))
        # merge: picks "other" for the changed line, keeps rest; guarded by base hash
        merged = "one\nTWO\nthree\n"
        r = self.call("apply", {"path": str(self.repo), "other": str(self.other),
                                "items": [{"rel": "a.txt", "mode": "merge", "content": merged, "base": f["base"]}]})[1]
        self.assertTrue(r["results"][0]["ok"], r); self.assertEqual((self.repo / "a.txt").read_text(), merged)
        self.assertTrue(r["backup"] and (Path(r["backup"]) / "a.txt").read_text() == "one\ntwo\nthree\n")
        stale = self.call("apply", {"path": str(self.repo), "other": str(self.other),
                                    "items": [{"rel": "a.txt", "mode": "merge", "content": "x", "base": f["base"]}]})[1]
        self.assertFalse(stale["results"][0]["ok"]); self.assertIn("changed since", stale["results"][0]["err"])
        # take / join / delete
        r = self.call("apply", {"path": str(self.repo), "other": str(self.other), "items": [
            {"rel": "new.txt", "mode": "take"}, {"rel": "a.txt", "mode": "join"}, {"rel": "mine.txt", "mode": "delete"}]})[1]
        self.assertTrue(all(x["ok"] for x in r["results"]), r)
        self.assertEqual((self.repo / "new.txt").read_text(), "only other\n"); self.assertFalse((self.repo / "mine.txt").exists())
        self.assertEqual((self.repo / "a.txt").read_text(), "one\nTWO\nthree\nfour\n")
        self.assertEqual((self.other / "a.txt").read_text(), "one\nTWO\nthree\nfour\n")      # other side untouched
        # escapes and .git are rejected per item, never written
        r = self.call("apply", {"path": str(self.repo), "other": str(self.other), "items": [
            {"rel": "../escape.txt", "mode": "take"}, {"rel": ".git/config", "mode": "delete"}, {"rel": "a.txt", "mode": "zap"}, "junk"]})[1]
        self.assertFalse(any(x["ok"] for x in r["results"])); self.assertFalse((self.repo.parent / "escape.txt").exists())
        self.assertTrue((self.repo / ".git" / "config").exists())

    def test_compare_single_file_and_eol(self):
        self.setup_compare()
        f = self.other / "one.txt"; f.write_bytes(b"x\r\ny\r\n")
        (self.repo / "one.txt").write_bytes(b"x\ny\n")
        d = self.cmp(**{"other": str(f), "target": "one.txt"})
        self.assertEqual(d["same"], 1)                                   # CRLF ignored by default
        d = self.call("compare", {"path": str(self.repo), "other": str(f), "target": "one.txt", "eol": False})[1]
        self.assertEqual([x["p"] for x in d["changed"]], ["one.txt"])
        self.assertEqual(self.call("compare", {"path": str(self.repo), "other": str(f), "target": "../x"})[0], 400)


if __name__ == "__main__":
    unittest.main()
