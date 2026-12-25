"""Phase 5: golden path ("New web service"). Inputs are checked, the plan has safe defaults, nothing is saved before
confirmation, the app files and workflow are sound, costs are listed, and Propose change includes the app side.
Run:  python3 -m unittest discover -s tests -v"""
import json
import shutil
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
from orca import gitops, golden  # noqa: E402
from orca.server import App, serve  # noqa: E402


class Plan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = App(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def preview(self, **kw):
        return golden.preview(dict({"name": "shop-api", "size": "small", "database": True}, **kw), self.app.analyze)

    def test_inputs(self):
        for bad in ({"name": "a"}, {"name": "shop api"}, {"name": "-x-"}, {"name": "ok-name", "size": "huge"},
                    {"name": "ok-name", "repo": "not a repo"}):
            with self.assertRaises(ValueError, msg=bad):
                golden.normalize(bad)
        s = golden.normalize({"name": "shop-api", "repo": "https://github.com/acme/shop.git"})
        self.assertEqual((s["repo"], s["size"], s["database"]), ("acme/shop", "small", False))

    def test_every_variant_is_clean_and_safe(self):
        for size in golden.SIZES:
            for db in (False, True):
                p = self.preview(size=size, database=db)
                a = self.app.analyze(p["graph"])
                self.assertEqual(a["errors"], 0, (size, db, [i["msg"] for i in a["issues"] if i["sev"] == "error"]))
                self.assertEqual({i["code"] for i in a["issues"]}, {"plain_http"}, "only the documented HTTP warning")
                hcl = a["hcl"]
                self.assertNotIn("0.0.0.0/0\n    from_port   = 22", hcl)
                self.assertNotIn("from_port   = 22", hcl, "no SSH")
                self.assertIn('"required"', hcl, "IMDSv2")
                self.assertIn("encrypted", hcl)
                self.assertIn('path                = "/healthz"', hcl)
                self.assertIn("scan_on_push = true", hcl)
                self.assertIn("retention_in_days = 30", hcl)
                self.assertIn("aws_cloudwatch_metric_alarm", hcl)
                self.assertNotRegex(hcl, r"(?m)^\s*(password|master_password)\s*=", "no database password in code")
                if db:
                    self.assertIn("publicly_accessible", hcl)
                    self.assertRegex(hcl, r"deletion_protection +=  *true")
                    self.assertIn("manage_master_user_password", hcl)
                    self.assertIn("secretsmanager:GetSecretValue", hcl)

    def test_app_security_group_only_from_load_balancer(self):
        g = self.preview()["graph"]
        sgs = {n["name"]: n for n in g["nodes"] if n["type"] == "aws_security_group"}
        self.assertEqual([r.get("sg") for r in sgs["app"]["attrs"]["ingress"]], [sgs["alb"]["id"]])
        self.assertEqual([r.get("sg") for r in sgs["db"]["attrs"]["ingress"]], [sgs["app"]["id"]])
        self.assertNotIn("cidr", sgs["app"]["attrs"]["ingress"][0])

    def test_costs(self):
        c = self.preview(size="small", database=False)["costs"]
        self.assertAlmostEqual(c["total"], round(sum(i["monthly"] for i in c["items"]), 2))
        self.assertTrue(any("EC2 t3.small" in i["item"] for i in c["items"]))
        self.assertIn("estimate", c["note"])
        big = self.preview(size="large", database=True)["costs"]
        self.assertGreater(big["total"], c["total"])
        self.assertTrue(any("multi-AZ" in i["item"] for i in big["items"]))

    def test_files(self):
        p = self.preview()
        paths = [f["path"] for f in p["files"]]
        for want in ("apps/shop-api/Dockerfile", "apps/shop-api/app.py", ".github/workflows/shop-api-app.yml"):
            self.assertIn(want, paths)
        files = {f["path"]: f["text"] for f in p["files"]}
        self.assertIn("HEALTHCHECK", files["apps/shop-api/Dockerfile"])
        self.assertIn("USER app", files["apps/shop-api/Dockerfile"], "the container does not run as root")
        wf = files[".github/workflows/shop-api-app.yml"]
        for bad in ("aws-access-key-id", "aws-secret-access-key", "secrets."):
            self.assertNotIn(bad, wf)
        self.assertIn("id-token: write", wf)
        self.assertIn('environment: "production"', wf)
        self.assertIn("--log-driver awslogs", wf)
        self.assertIn("ssm send-command", wf)
        compile(files["apps/shop-api/app.py"], "app.py", "exec")

    def test_starter_app_answers_health(self):
        import importlib.util
        import socket
        files = {f["path"]: f["text"] for f in self.preview()["files"]}
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "app.py").write_text(files["apps/shop-api/app.py"])
            spec = importlib.util.spec_from_file_location("starter_app", Path(t) / "app.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            srv = mod.ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/healthz") as r:
                    self.assertEqual((r.status, json.loads(r.read())), (200, {"status": "ok"}))
            finally:
                srv.shutdown()
                srv.server_close()

    def test_workflow_lints_when_actionlint_is_installed(self):
        exe = shutil.which("actionlint")
        if not exe:
            self.skipTest("actionlint not installed (optional)")
        files = {f["path"]: f["text"] for f in self.preview()["files"]}
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(["git", "init", "-q", t], check=True)
            wf = Path(t) / ".github/workflows/shop-api-app.yml"
            wf.parent.mkdir(parents=True)
            wf.write_text(files[".github/workflows/shop-api-app.yml"])
            r = subprocess.run([exe, "-shellcheck="], cwd=t, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_terraform_fmt_when_installed(self):
        exe = shutil.which("terraform") or shutil.which("tofu")
        if not exe or "fake" in Path(exe).read_text(errors="ignore")[:400]:
            self.skipTest("terraform not installed (optional)")
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "main.tf").write_text(self.app.analyze(self.preview(size="large")["graph"])["hcl"])
            r = subprocess.run([exe, "fmt", "-check", "-diff", t], capture_output=True, text=True, env={"CHECKPOINT_DISABLE": "1", "PATH": "/usr/bin:/bin"})
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_proposal_includes_the_app(self):
        g = self.preview()["graph"]
        g["project"]["id"] = "shop-api"
        cfg = gitops.normalize({"repo": "acme/shop", "apply_role": "arn:aws:iam::123456789012:role/a"}, "shop-api")
        files = gitops.files_for(g, self.app.analyze(g), cfg)
        self.assertIn("apps/shop-api/Dockerfile", files)
        self.assertIn("arn:aws:iam::123456789012:role/a", files[".github/workflows/shop-api-app.yml"])
        self.assertIn("infra/shop-api/main.tf", files)


class GeneratorFixes(unittest.TestCase):
    """Two fixes found while building this: settings without a field were dropped, and heredocs broke = alignment."""

    def test_unmodelled_settings_are_written_back(self):
        from orca import providers
        from orca.model import empty_graph
        src = ('resource "aws_vpc" "main" {\n  cidr_block = "10.0.0.0/16"\n}\n'
               'resource "aws_lb_target_group" "app" {\n  name     = "x"\n  port     = 80\n  protocol = "HTTP"\n'
               '  vpc_id   = aws_vpc.main.id\n  deregistration_delay = 30\n  health_check {\n    path = "/h"\n  }\n}\n')
        g = empty_graph("x", "x", "aws")
        r = providers.get("aws").parse(src)
        g["nodes"], g["edges"] = r.nodes, r.edges
        hcl = App(Path(tempfile.mkdtemp())).analyze(g)["hcl"]
        self.assertIn("deregistration_delay = 30", hcl)
        self.assertIn('  health_check {\n    path = "/h"\n  }', hcl)

    def test_heredoc_stays_in_the_alignment_group(self):
        from orca import hcl
        out = hcl.align(["  ami = 1", "  user_data = <<-EOT", "    echo hi", "  EOT", "  iam_instance_profile = x"])
        self.assertEqual(out, ["  ami                  = 1", "  user_data            = <<-EOT", "    echo hi", "  EOT",
                               "  iam_instance_profile = x"])


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.httpd, self.app = serve("127.0.0.1", 0, Path(self.tmp.name) / "data")
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api{path}", None if body is None else json.dumps(body).encode(),
                                     {"X-Orca-Token": self.app.token, "Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_preview_saves_nothing_then_create(self):
        body = {"name": "shop-api", "size": "medium", "database": True, "repo": "acme/shop"}
        code, p = self.call("POST", "/golden/preview", body)
        self.assertEqual(code, 200)
        self.assertNotIn("graph", p)
        self.assertEqual(self.app.store.list(), [])
        code, r = self.call("POST", "/golden/create", dict(body, confirm="0" * 12))
        self.assertEqual(code, 409, "create only what was previewed")
        code, r = self.call("POST", "/golden/create", dict(body, confirm=p["analysis"]["hash"]))
        self.assertEqual(code, 200, r)
        g = self.app.store.load(r["project"]["id"])
        self.assertEqual(g["settings"]["git"]["repo"], "acme/shop")
        self.assertEqual(g["settings"]["service"]["name"], "shop-api")
        self.assertEqual(r["analysis"]["errors"], 0)
        self.assertEqual(self.call("POST", "/golden/preview", {"name": "Bad name"})[0], 400)


if __name__ == "__main__":
    unittest.main()
