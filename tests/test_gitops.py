"""Phase 3: Git-based changes. Linking, the generated workflow, the CI helper (redaction, fingerprint, reviewed plan),
Propose change against a local bare repo standing in for GitHub, and reading pull requests back.
Nothing here talks to GitHub or AWS.  Run:  python3 -m unittest discover -s tests -v"""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orca import gitops, loom_core as core, remote_state  # noqa: E402
from orca.server import serve  # noqa: E402
from orca.templates import build  # noqa: E402

sys.path.insert(0, str(ROOT / "orca" / "ci"))
import ci  # noqa: E402

FAKE_KEY = "AKIA" + "ABCDEFGHIJKLMNOP"      # built at runtime so secret scanners don't flag the test file
PLAN_ROLE = "arn:aws:iam::123456789012:role/orcastrator-shop-plan"
APPLY_ROLE = "arn:aws:iam::123456789012:role/orcastrator-shop-apply"
GENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env={**os.environ, **GENV}).stdout


def project(remote=True, roles=True):
    g = build("web-server", "Shop")
    g["project"]["id"] = "shop"
    if remote:
        g["settings"]["backend"] = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state"}, "shop")
    cfg = gitops.normalize({"repo": "acme/infra", "plan_role": PLAN_ROLE if roles else "", "apply_role": APPLY_ROLE if roles else ""}, "shop")
    return g, cfg


def job(wf, name):
    """The text of one job in the generated workflow."""
    part = wf.split(f"\n  {name}:\n", 1)[1]
    return part.split("\n\n", 1)[0]


class Linking(unittest.TestCase):
    def test_normalize(self):
        c = gitops.normalize({"repo": "https://github.com/acme/infra.git"}, "shop")
        self.assertEqual((c["repo"], c["base"], c["dir"]), ("acme/infra", "main", "infra/shop"))
        self.assertEqual(gitops.normalize({}, "shop"), {})
        for bad in ({"repo": "acme"}, {"repo": "acme/../x"}, {"repo": "acme/infra", "dir": "../up"},
                    {"repo": "acme/infra", "dir": ".github/workflows"}, {"repo": "acme/infra", "base": "-x"},
                    {"repo": "acme/infra", "plan_role": "role/x"},
                    {"repo": "acme/infra", "plan_role": PLAN_ROLE, "apply_role": PLAN_ROLE}):
            with self.assertRaises(ValueError, msg=bad):
                gitops.normalize(bad, "shop")


class Workflow(unittest.TestCase):
    def setUp(self):
        self.g, self.cfg = project()
        self.wf = gitops.workflow(self.g, self.cfg)

    def test_no_stored_aws_keys(self):
        for bad in ("aws-access-key-id", "aws-secret-access-key", "AWS_SECRET", "AWS_ACCESS_KEY", "secrets."):
            self.assertNotIn(bad, self.wf)
        self.assertIn("permissions:\n  contents: read\n", self.wf)
        self.assertNotIn("pull_request_target", self.wf)

    def test_check_job_has_no_aws(self):
        c = job(self.wf, "check")
        self.assertNotIn("id-token", c)
        self.assertNotIn("configure-aws-credentials", c)
        self.assertIn("terraform fmt -check", c)
        self.assertIn("terraform validate", c)
        self.assertIn("init -backend=false", c)

    def test_plan_job(self):
        p = job(self.wf, "plan")
        self.assertIn("github.event.pull_request.head.repo.full_name == github.repository", p, "forks get no AWS access")
        self.assertIn("id-token: write", p)
        self.assertIn(PLAN_ROLE, p)
        self.assertNotIn(APPLY_ROLE, p)
        self.assertIn("-lock=false", p, "the read-only role cannot write the lock file")
        self.assertIn("ci.py\" redact", p)
        self.assertIn("rm -f plan.raw.json", p)
        self.assertLess(p.index("rm -f tfplan"), p.index("upload-artifact"), "the raw plan never leaves the runner")
        upload = p.split("upload-artifact", 1)[1].split("- name:", 1)[0]
        self.assertNotIn("tfplan", upload)
        self.assertNotIn("raw", upload)

    def test_apply_job(self):
        a = job(self.wf, "apply")
        self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", a)
        self.assertIn('environment: "production"', a)
        self.assertIn(APPLY_ROLE, a)
        self.assertNotIn(PLAN_ROLE, a)
        self.assertNotIn("-lock=false", a)
        i_rev, i_cmp, i_apply = a.index("reviewed-plan"), a.index("ci.py compare"), a.index("terraform apply")
        self.assertLess(i_rev, i_cmp)
        self.assertLess(i_cmp, i_apply, "compare with the reviewed plan before applying")
        self.assertIn("terraform apply -no-color tfplan", a, "apply exactly the plan that was compared")

    def test_without_remote_state_or_roles(self):
        g, cfg = project(remote=False)
        wf = gitops.workflow(g, cfg)
        self.assertNotIn("\n  plan:\n", wf)
        self.assertNotIn("\n  apply:\n", wf)
        self.assertIn("Switch it to S3", wf)
        g, cfg = project(roles=False)
        wf = gitops.workflow(g, cfg)
        self.assertNotIn("\n  plan:\n", wf)
        self.assertIn("set the read-only plan role", wf)

    def test_parses_as_yaml_when_available(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed (optional)")
        d = yaml.safe_load(self.wf)
        self.assertEqual(set(d["jobs"]), {"check", "plan", "apply"})
        self.assertEqual(d["jobs"]["plan"]["permissions"]["id-token"], "write")
        self.assertEqual(d["permissions"], {"contents": "read"})

    def test_roles_terraform(self):
        tf = gitops.aws_roles_terraform(self.g, self.cfg)
        self.assertIn('"repo:acme/infra:pull_request"', tf)
        self.assertIn('"repo:acme/infra:environment:production"', tf)
        self.assertIn("ReadOnlyAccess", tf)
        self.assertIn("token.actions.githubusercontent.com", tf)
        self.assertIn("orcastrator/shop/terraform.tfstate.tflock", tf)
        self.assertNotIn("secret", tf.lower())

    def test_files_for_a_proposal(self):
        self.g["settings"]["git"] = dict(self.cfg, clone="/home/me/code/infra")
        a = {"hcl": "# tf\n", "hash": "abc", "issues": []}
        f = gitops.files_for(self.g, a, self.cfg)
        self.assertEqual(set(f), {"infra/shop/main.tf", "infra/shop/shop.orca.json", "infra/shop/.orcastrator.json",
                                  ".github/workflows/orcastrator-shop.yml", ".orcastrator/ci.py"})
        self.assertNotIn("/home/me", f["infra/shop/shop.orca.json"], "local paths stay on this computer")


class Helper(unittest.TestCase):
    PLAN = {"format_version": "1.2", "terraform_version": "1.11.4",
            "prior_state": {"values": {"root_module": {"resources": [{"values": {"password": "prior-secret"}}]}}},
            "variables": {"db_password": {"value": "var-secret"}},
            "configuration": {"provider_config": {"aws": {"expressions": {"access_key": {"constant_value": FAKE_KEY}}}}},
            "resource_changes": [
                {"address": "aws_db_instance.main", "mode": "managed", "type": "aws_db_instance", "name": "main",
                 "change": {"actions": ["create"], "before": None,
                            "after": {"identifier": "shop-db", "password": "plain-secret", "tags": {"k": "v"},
                                      "nested": {"inner": "sensitive-inner"}, "publicly_accessible": False, "storage_encrypted": True},
                            "after_sensitive": {"nested": {"inner": True}}, "after_unknown": {"arn": True}}},
                {"address": "aws_instance.web", "mode": "managed", "type": "aws_instance", "name": "web",
                 "change": {"actions": ["update"], "before": {"user_data": "export K=1"},
                            "after": {"user_data": "export K=2", "note": f"key {FAKE_KEY} here"}, "after_unknown": {}}}],
            "output_changes": {"db_pw": {"actions": ["create"], "after": "out-secret", "after_sensitive": True},
                               "url": {"actions": ["create"], "after": "http://x"}}}

    def test_redact_removes_every_secret(self):
        r = ci.redact(self.PLAN)
        text = json.dumps(r)
        for s in ("prior-secret", "var-secret", FAKE_KEY, "plain-secret", "sensitive-inner", "export K", "out-secret"):
            self.assertNotIn(s, text)
        for k in ("prior_state", "variables", "configuration", "planned_values"):
            self.assertNotIn(k, r)
        self.assertIn("shop-db", text)
        self.assertEqual(r["output_changes"]["url"]["after"], "http://x")

    def test_fingerprint_and_compare(self):
        a, b = ci.redact(self.PLAN), ci.redact(json.loads(json.dumps(self.PLAN)))
        self.assertEqual(ci.fingerprint(a), ci.fingerprint(b))
        p2 = json.loads(json.dumps(self.PLAN))
        p2["resource_changes"][0]["change"]["after"]["identifier"] = "other-db"
        self.assertNotEqual(ci.fingerprint(a), ci.fingerprint(ci.redact(p2)))
        p3 = json.loads(json.dumps(self.PLAN))
        p3["prior_state"] = {}
        self.assertEqual(ci.fingerprint(a), ci.fingerprint(ci.redact(p3)), "only the changes count")
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "raw.json").write_text(json.dumps(self.PLAN))
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "orca/ci/ci.py"), *a], capture_output=True, text=True, cwd=t)
            self.assertEqual(run("redact", "raw.json", "plan.json").returncode, 0)
            self.assertTrue((t / "plan.sha256").is_file())
            (t / "reviewed").mkdir()
            (t / "reviewed/plan.sha256").write_text((t / "plan.sha256").read_text())
            self.assertEqual(run("compare", "reviewed/plan.sha256", "plan.json").returncode, 0)
            (t / "reviewed/plan.sha256").write_text("0" * 64)
            r = run("compare", "reviewed/plan.sha256", "plan.json")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("changed since it was reviewed", r.stdout + r.stderr)
            r = run("summary", "plan.json", "shop")
            self.assertIn("1 to add, 1 to change, 0 to destroy", r.stdout)
            self.assertIn("<!-- orcastrator-plan", r.stdout)

    def test_reviewed_plan_with_fake_gh(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            gh = t / "gh"
            gh.write_text("#!/bin/sh\n"
                          "case \"$1 $2\" in\n"
                          "  'api repos/acme/infra/commits/m1/pulls') echo '[{\"number\":7,\"merged_at\":\"x\",\"head\":{\"sha\":\"h1\"}}]';;\n"
                          "  'run list') echo '[{\"databaseId\":42}]';;\n"
                          "  'run download') mkdir -p \"$7\" && echo abc > \"$7/plan.sha256\";;\n"
                          "  *) echo unexpected \"$@\" >&2; exit 1;;\n"
                          "esac\n")
            gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
            env = {**os.environ, "PATH": f"{t}{os.pathsep}{os.environ['PATH']}", "GITHUB_REPOSITORY": "acme/infra", "GITHUB_SHA": "m1"}
            r = subprocess.run([sys.executable, str(ROOT / "orca/ci/ci.py"), "reviewed-plan", "orcastrator-shop.yml", "art", str(t / "rev")],
                               capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("pull request #7, run 42", r.stdout)
            self.assertEqual((t / "rev/plan.sha256").read_text().strip(), "abc")
            env["GITHUB_SHA"] = "direct-push"
            gh.write_text("#!/bin/sh\necho '[]'\n")
            r = subprocess.run([sys.executable, str(ROOT / "orca/ci/ci.py"), "reviewed-plan", "w", "a", str(t / "x")],
                               capture_output=True, text=True, env=env)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("did not come from a merged pull request", r.stdout + r.stderr)


class FakeLogin:
    def __init__(self, connected=True):
        self.connected = connected

    def status(self):
        return {"connected": self.connected, "login": "octo", "name": "Octo Cat"}

    def access_token(self):
        return None                      # the bare repo needs no auth


class Propose(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.bare = t / "infra.git"
        git(t, "init", "-q", "--bare", "-b", "main", str(self.bare))
        seed = t / "seed"
        git(t, "clone", "-q", str(self.bare), str(seed))
        (seed / "README.md").write_text("infra\n")
        git(seed, "add", "-A"); git(seed, "commit", "-qm", "init"); git(seed, "push", "-q", "origin", "HEAD:main")
        self.clone = t / "clone"
        git(t, "clone", "-q", str(self.bare), str(self.clone))
        git(self.clone, "remote", "set-url", "origin", "https://github.com/acme/infra.git")
        git(self.clone, "config", f"url.{self.bare}.insteadOf", "https://github.com/acme/infra.git")
        (self.clone / "local-work.txt").write_text("uncommitted\n")       # the person's own work in progress
        self.saved = (core.GH_LOGIN, core.gh, core.origin_repo)
        self.calls = []
        core.GH_LOGIN = FakeLogin()
        core.gh = self.fake_gh
        # git's insteadOf points github.com at the local bare repo, so `remote get-url` shows the local path:
        # read the configured URL instead, as GitHub would see it.
        core.origin_repo = lambda cwd: git(cwd, "config", "remote.origin.url").strip().split("github.com/")[1].removesuffix(".git")
        self.g, self.cfg = project()
        self.cfg["clone"] = str(self.clone)
        self.analysis = {"hcl": "# main.tf v1\n", "hash": "abc123", "issues": []}

    def tearDown(self):
        core.GH_LOGIN, core.gh, core.origin_repo = self.saved
        self.tmp.cleanup()

    def fake_gh(self, path, token, method="GET", body=None, _retry=True):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/repos/acme/infra/pulls":
            return {"number": 12, "html_url": "https://github.com/acme/infra/pull/12"}
        raise AssertionError(f"unexpected GitHub call {method} {path}")

    def test_propose_opens_a_pull_request(self):
        rec = gitops.propose(self.g, self.analysis, self.cfg, Path(self.tmp.name) / "wt", title="Add web server")
        self.assertEqual(rec["number"], 12)
        self.assertTrue(rec["branch"].startswith("orcastrator/shop/"))
        method, path, body = self.calls[-1]
        self.assertEqual((body["head"], body["base"], body["title"]), (rec["branch"], "main", "Add web server"))
        self.assertIn("plans again and applies only if the plan is the same", body["body"])
        files = git(self.bare, "ls-tree", "-r", "--name-only", rec["branch"]).split()
        for f in ("infra/shop/main.tf", "infra/shop/shop.orca.json", ".github/workflows/orcastrator-shop.yml", ".orcastrator/ci.py"):
            self.assertIn(f, files)
        self.assertEqual(git(self.bare, "show", f"{rec['branch']}:infra/shop/main.tf"), "# main.tf v1\n")
        # the person's checkout is untouched
        self.assertEqual(git(self.clone, "status", "--porcelain").strip(), "?? local-work.txt")
        self.assertEqual(git(self.clone, "branch", "--show-current").strip(), "main")
        self.assertNotIn("orcastrator/", git(self.clone, "branch"))
        self.assertNotIn("wt", git(self.clone, "worktree", "list"))

    def test_nothing_to_propose(self):
        rec = gitops.propose(self.g, self.analysis, self.cfg, Path(self.tmp.name) / "wt", clock=lambda: 1000)
        git(self.bare, "update-ref", "refs/heads/main", rec["sha"])                # "merged"
        with self.assertRaises(gitops.GitOpsError) as e:
            gitops.propose(self.g, self.analysis, self.cfg, Path(self.tmp.name) / "wt", clock=lambda: 2000)
        self.assertIn("Nothing to propose", str(e.exception))

    def test_needs_login_and_the_right_clone(self):
        core.GH_LOGIN = FakeLogin(connected=False)
        with self.assertRaises(gitops.GitOpsError) as e:
            gitops.propose(self.g, self.analysis, self.cfg, Path(self.tmp.name) / "wt")
        self.assertIn("Log in with GitHub", str(e.exception))
        core.GH_LOGIN = FakeLogin()
        with self.assertRaises(gitops.GitOpsError):
            gitops.check_clone(dict(self.cfg, repo="acme/other"))
        with self.assertRaises(gitops.GitOpsError):
            gitops.check_clone(dict(self.cfg, clone=self.tmp.name))


class Status(unittest.TestCase):
    def setUp(self):
        self.saved = (core.GH_LOGIN, core.gh)
        core.GH_LOGIN = FakeLogin()
        meta = json.dumps({"project": "shop", "fingerprint": "f" * 64, "counts": {"add": 2, "change": 0, "destroy": 0, "replace": 0},
                           "changes": [], "policy": {"blocked": 0, "warned": 1}})
        self.responses = {
            "/repos/acme/infra/pulls?state=all&per_page=30&sort=created&direction=desc": [
                {"number": 3, "title": "Shop v2", "html_url": "u3", "state": "closed", "merged_at": "t", "merge_commit_sha": "m3",
                 "head": {"ref": "orcastrator/shop/20260101-000000", "sha": "h3"}},
                {"number": 4, "title": "Someone else", "html_url": "u4", "state": "open", "merged_at": None,
                 "head": {"ref": "feature/x", "sha": "h4"}}],
            "/repos/acme/infra/commits/h3/check-runs?per_page=50": {"check_runs": [
                {"name": "Plan (read-only role)", "status": "completed", "conclusion": "success", "html_url": "c1"}]},
            "/repos/acme/infra/issues/3/comments?per_page=50": [
                {"body": "hello"}, {"body": f"### Terraform plan\n<!-- orcastrator-plan {meta} -->", "html_url": "pc"}],
            "/repos/acme/infra/actions/workflows/orcastrator-shop.yml/runs?event=push&branch=main&per_page=20": {"workflow_runs": [
                {"head_sha": "m3", "head_commit": {"message": "Shop v2\n\nbody"}, "status": "completed", "conclusion": "success",
                 "html_url": "r1", "created_at": "2026-01-01T00:00:00Z", "id": 9}]},
        }
        core.gh = lambda path, token, method="GET", body=None, _retry=True: self.responses[path]

    def tearDown(self):
        core.GH_LOGIN, core.gh = self.saved

    def test_status_links_commits_to_deployments(self):
        g, cfg = project()
        st = gitops.status(g, cfg, [])
        self.assertEqual([p["number"] for p in st["pulls"]], [3], "only this project's branches")
        p = st["pulls"][0]
        self.assertEqual(p["checks"]["state"], "success")
        self.assertEqual(p["plan"]["counts"]["add"], 2)
        self.assertEqual(p["deployment"]["run"], 9)
        self.assertEqual(st["deployments"][0]["message"], "Shop v2")


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name) / "data")
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pid = cls.app.store.create("shop", build("web-server", "shop"))["project"]["id"]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.httpd.server_close(); cls.tmp.cleanup()

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api{path}", None if body is None else json.dumps(body).encode(),
                                     {"X-Orca-Token": self.app.token, "Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read()) if r.headers.get_content_type() == "application/json" else None
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_link_validate_and_refuse(self):
        self.assertEqual(self.call("POST", f"/project/{self.pid}/git", {"git": {"repo": "nope"}})[0], 400)
        code, r = self.call("POST", f"/project/{self.pid}/git", {"git": {"repo": "acme/infra", "clone": self.tmp.name}})
        self.assertEqual(code, 400)
        self.assertIn("not a git repository", r["error"])
        code, r = self.call("POST", f"/project/{self.pid}/git", {"git": {"repo": "acme/infra"}})
        self.assertEqual(code, 200)
        code, r = self.call("GET", f"/project/{self.pid}/git")
        self.assertIn("name:", r["workflow"])
        self.assertIn("aws_iam_openid_connect_provider", r["roles_tf"])
        self.assertFalse(r["clone_ok"])
        saved = core.GH_LOGIN
        core.GH_LOGIN = FakeLogin(connected=False)
        try:
            code, r = self.call("POST", f"/project/{self.pid}/git/propose", {})
        finally:
            core.GH_LOGIN = saved
        self.assertEqual(code, 409)
        self.assertIn("Log in with GitHub", r["error"])


if __name__ == "__main__":
    unittest.main()
