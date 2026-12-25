"""Phase 6: environments. Separate settings and state per environment, versions that move dev -> staging -> production
unchanged, production approval enforced on the server, and the workflow's promotion jobs.
Run:  python3 -m unittest discover -s tests -v"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orca import envs, gitops, remote_state  # noqa: E402
from orca.server import serve  # noqa: E402
from orca.templates import build  # noqa: E402

FAKE_TF = ROOT / "tests" / "fake_terraform.py"


class Rules(unittest.TestCase):
    def test_normalize(self):
        c = envs.normalize({"enabled": True, "items": {"dev": {"instance_type": "t3.micro", "profile": "dev"}}}, None)
        self.assertTrue(c["enabled"])
        self.assertEqual(c["items"]["dev"]["instance_type"], "t3.micro")
        for bad in ({"items": {"dev": {"region": "mars-1"}}}, {"items": {"staging": {"role_arn": "nope"}}},
                    {"items": {"dev": {"instance_type": "huge"}}}, {"items": {"dev": {"profile": "a b"}}}):
            with self.assertRaises(ValueError, msg=bad):
                envs.normalize(bad, None)
        cur = envs.defaults()
        cur["pins"] = {"production": {"version": "abc", "approval": {"by": "me"}}}
        c = envs.normalize({"enabled": True, "pins": {"production": {"version": "forged"}}}, cur)
        self.assertEqual(c["pins"]["production"]["version"], "abc", "pins and approvals never come from the page")

    def test_graph_for(self):
        g = build("three-tier", "shop")
        g["project"]["id"] = "shop"
        g["settings"]["backend"] = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state"}, "shop")
        g["settings"]["environments"] = envs.normalize({"enabled": True, "items": {
            "dev": {"region": "eu-west-1", "instance_type": "t3.nano", "db_instance_class": "db.t4g.micro", "profile": "dev"},
            "production": {"multi_az": True}}}, None)
        dev, prod = envs.graph_for(g, "dev"), envs.graph_for(g, "production")
        self.assertEqual(dev["settings"]["region"], "eu-west-1")
        self.assertEqual(dev["settings"]["profile"], "dev")
        self.assertEqual(dev["settings"]["_state_key"], "orcastrator/shop/dev/terraform.tfstate")
        self.assertEqual(prod["settings"]["_state_key"], "orcastrator/shop/production/terraform.tfstate")
        self.assertTrue(all(n["attrs"]["instance_type"] == "t3.nano" for n in dev["nodes"] if n["type"] == "aws_instance"))
        self.assertTrue(all(n["attrs"]["multi_az"] for n in prod["nodes"] if n["type"] == "aws_db_instance"))
        self.assertNotIn("_env", g["settings"], "the project itself is not changed")
        from orca.server import App
        app = App(Path(tempfile.mkdtemp()))
        hd, hp = app.analyze(dev)["hcl"], app.analyze(prod)["hcl"]
        self.assertIn('key          = "orcastrator/shop/dev/terraform.tfstate"', hd)
        self.assertIn('Environment = "production"', hp)

    def test_versions_ignore_layout(self):
        g = build("web-server", "shop")
        v1 = envs.version_id(envs.snapshot(g))
        for n in g["nodes"]:
            n["x"] = n.get("x", 0) + 50
        g["settings"]["environments"] = {"enabled": True}
        self.assertEqual(envs.version_id(envs.snapshot(g)), v1, "moving boxes or changing environments is not a new version")
        g["nodes"][0]["attrs"]["tags"] = {"team": "x"}
        self.assertNotEqual(envs.version_id(envs.snapshot(g)), v1)

    def test_promotion_rules(self):
        c = envs.defaults()
        with self.assertRaises(RuntimeError):
            envs.promote(c, "dev", "staging", "me")
        envs.release(c, "a" * 12, "me")
        with self.assertRaises(RuntimeError, msg="only what runs in dev moves on"):
            envs.promote(c, "dev", "staging", "me")
        envs.mark_applied(c, "dev", "a" * 12)
        with self.assertRaises(ValueError, msg="one step at a time"):
            envs.promote(c, "dev", "production", "me")
        envs.promote(c, "dev", "staging", "me")
        self.assertEqual(c["pins"]["staging"]["version"], "a" * 12)
        envs.mark_applied(c, "staging", "a" * 12)
        envs.promote(c, "staging", "production", "me")
        with self.assertRaises(RuntimeError):
            envs.check_run(c, "production", "apply")
        envs.check_run(c, "production", "plan")
        with self.assertRaises(ValueError):
            envs.approve(c, "a" * 12, "me", "ok")
        with self.assertRaises(RuntimeError):
            envs.approve(c, "b" * 12, "me", "a long enough reason")
        envs.approve(c, "a" * 12, "me", "Staging passed the smoke tests")
        envs.check_run(c, "production", "apply")


class Workflow(unittest.TestCase):
    def setUp(self):
        g = build("web-server", "Shop")
        g["project"]["id"] = "shop"
        g["settings"]["backend"] = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state"}, "shop")
        g["settings"]["environments"] = envs.normalize({"enabled": True, "items": {"production": {"apply_role": "arn:aws:iam::210987654321:role/prod"}}}, None)
        self.g = g
        self.cfg = gitops.normalize({"repo": "acme/infra", "plan_role": "arn:aws:iam::123456789012:role/p",
                                     "apply_role": "arn:aws:iam::123456789012:role/a"}, "shop")
        self.wf = gitops.workflow(g, self.cfg, list(envs.ENVS))

    def job(self, name):
        return self.wf.split(f"\n  {name}:\n", 1)[1].split("\n\n", 1)[0]

    def test_dev_after_merge_and_promotion_by_dispatch(self):
        self.assertIn('TF_DIR: "infra/shop/envs/dev"', self.wf)
        self.assertIn('environment: "dev"', self.job("apply"))
        self.assertIn("workflow_dispatch:", self.wf)
        self.assertIn('options: ["staging", "production"]', self.wf)
        plan, promote = self.job("promote-plan"), self.job("promote")
        self.assertNotIn("environment:", plan.replace("inputs.environment", ""), "the plan shown to approvers runs before the gate")
        self.assertIn("environment: ${{ inputs.environment }}", promote)
        self.assertIn('ci.py deployed "$PREVIOUS" "$SHA"', plan)
        self.assertIn("inputs.environment == 'production' && 'arn:aws:iam::210987654321:role/prod'", promote)
        self.assertNotIn("arn:aws:iam::210987654321:role/prod", plan, "the promotion plan uses the read-only role")
        self.assertLess(promote.index("ci.py compare"), promote.index("terraform apply"))
        for run in [l for l in self.wf.splitlines() if l.strip().startswith("run:")]:
            self.assertNotIn("${{ inputs.", run, "inputs never pasted into scripts")

    def test_files_and_roles(self):
        hcls = {e: f"# {e}\n" for e in envs.ENVS}
        files = gitops.files_for(self.g, {"hcl": "x", "hash": "h", "addr_map": {}}, self.cfg, hcls)
        self.assertEqual(files["infra/shop/envs/staging/main.tf"], "# staging\n")
        self.assertNotIn("infra/shop/main.tf", files)
        tf = gitops.aws_roles_terraform(self.g, self.cfg, list(envs.ENVS))
        for e in envs.ENVS:
            self.assertIn(f"repo:acme/infra:environment:{e}", tf)
        self.assertIn("repo:acme/infra:ref:refs/heads/main", tf)
        self.assertIn("orcastrator/shop/*/terraform.tfstate", tf)

    def test_deployed_check_with_fake_gh(self):
        sha = "a" * 40
        with tempfile.TemporaryDirectory() as t:
            gh = Path(t) / "gh"
            gh.write_text("#!/bin/sh\ncase \"$2\" in\n  *deployments?environment=staging*) echo '[{\"id\":5}]';;\n"
                          "  *deployments/5/statuses*) echo '[{\"state\":\"success\"}]';;\n  *) echo '[]';;\nesac\n")
            gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
            env = {**os.environ, "PATH": f"{t}{os.pathsep}{os.environ['PATH']}", "GITHUB_REPOSITORY": "acme/infra"}
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / "orca/ci/ci.py"), "deployed", *a], capture_output=True, text=True, env=env)
            self.assertEqual(run("staging", sha).returncode, 0)
            r = run("dev", sha)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("no successful deployment in dev", r.stdout + r.stderr)
            self.assertNotEqual(run("staging", "abc").returncode, 0, "full SHA only")


class Server(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        b = t / "bin"
        b.mkdir()
        tf = b / "terraform"
        tf.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE_TF} \"$@\"\n")
        tf.chmod(tf.stat().st_mode | stat.S_IEXEC)
        self.saved = {k: os.environ.get(k) for k in ("PATH", "FAKE_TF_LOG")}
        os.environ["PATH"] = f"{b}{os.pathsep}{os.environ['PATH']}"
        os.environ["FAKE_TF_LOG"] = str(t / "tf.log")
        self.httpd, self.app = serve("127.0.0.1", 0, t / "data")
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.pid = self.app.store.create("shop", build("web-server", "shop"))["project"]["id"]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api{path}", None if body is None else json.dumps(body).encode(),
                                     {"X-Orca-Token": self.app.token, "Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def run_env(self, env, action, **kw):
        code, r = self.call("POST", f"/project/{self.pid}/envs/{env}/run", dict(action=action, **kw))
        if code != 200:
            return code, r
        for _ in range(200):
            c, j = self.call("GET", f"/project/{self.pid}/job")
            if j["job"]["status"] != "running":
                return code, j["job"]
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_release_promote_approve(self):
        P = f"/project/{self.pid}"
        self.assertEqual(self.call("POST", P + "/envs/release", {})[0], 409, "environments are off")
        code, r = self.call("POST", P + "/envs", {"enabled": True, "items": {"dev": {"instance_type": "t3.nano"}}})
        self.assertEqual(code, 200, r)
        self.assertEqual(self.run_env("dev", "plan")[0], 409, "nothing released yet")
        code, r = self.call("POST", P + "/envs/release", {"note": "first"})
        v1 = r["config"]["pins"]["dev"]["version"]
        self.assertEqual(r["live_version"], v1)
        # the diagram changes after the release: dev still runs v1
        code, gr = self.call("GET", P)
        g = gr["graph"]
        next(n for n in g["nodes"] if n["type"] == "aws_instance")["attrs"]["instance_type"] = "t3.large"
        self.call("PUT", P, g)
        code, r = self.call("POST", P + "/envs/promote", {"from": "dev", "to": "staging"})
        self.assertEqual(code, 409, "only a version that runs in dev moves on")
        code, job = self.run_env("dev", "plan")
        self.assertEqual(job["status"], "ok", job)
        self.assertIn('instance_type               = "t3.nano"', (self.app.store.dir(self.pid) / "envs/dev/tf/main.tf").read_text())
        code, job = self.run_env("dev", "apply")
        self.assertEqual(job["status"], "ok", job)
        self.assertFalse((self.app.store.dir(self.pid) / "tf" / "main.tf").exists(), "environments do not touch the project's own folder")
        code, r = self.call("GET", P + "/envs")
        self.assertTrue(r["envs"]["dev"]["pin"]["applied"])
        self.assertNotEqual(r["live_version"], v1)
        code, r = self.call("POST", P + "/envs/promote", {"from": "dev", "to": "production"})
        self.assertEqual(code, 400)
        code, r = self.call("POST", P + "/envs/promote", {"from": "dev", "to": "staging"})
        self.assertEqual(r["config"]["pins"]["staging"]["version"], v1, "the same version, not the changed diagram")
        self.run_env("staging", "plan")
        code, job = self.run_env("staging", "apply")
        self.assertEqual(job["status"], "ok")
        staging_tf = (self.app.store.dir(self.pid) / "envs/staging/tf/main.tf").read_text()
        self.assertNotIn("t3.large", staging_tf)
        code, r = self.call("POST", P + "/envs/promote", {"from": "staging", "to": "production"})
        self.assertEqual(code, 200)
        self.run_env("production", "plan")
        code, r = self.run_env("production", "apply")
        self.assertEqual(code, 409)
        self.assertIn("approval", r["error"])
        self.assertEqual(self.call("POST", P + "/envs/approve", {"version": v1, "reason": "ok"})[0], 400)
        code, r = self.call("POST", P + "/envs/approve", {"version": v1, "reason": "Smoke tests passed in staging"})
        self.assertEqual(code, 200)
        # a page cannot forge or remove an approval by saving the diagram
        code, gr = self.call("GET", P)
        gr["graph"]["settings"]["environments"]["pins"]["production"]["approval"]["by"] = "someone else"
        self.call("PUT", P, gr["graph"])
        self.assertNotEqual(self.app.store.load(self.pid)["settings"]["environments"]["pins"]["production"]["approval"]["by"], "someone else")
        code, job = self.run_env("production", "apply")
        self.assertEqual(job["status"], "ok", job)
        self.assertEqual(self.run_env("production", "destroy", confirm="shop")[0], 409, "destroy needs <project>/<env>")
        code, r = self.call("GET", P + "/envs")
        self.assertEqual([x["event"] for x in r["log"]][:4], ["run", "approve", "run", "promote"])
        self.assertTrue(all(x.get("by") for x in r["log"]))


if __name__ == "__main__":
    unittest.main()
