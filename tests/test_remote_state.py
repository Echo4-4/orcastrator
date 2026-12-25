"""Phase 2: optional S3 remote state (encrypted, S3 native locking), version check, bucket steps and a safe migration.
A fake terraform stands in for the real one: nothing here talks to AWS.  Run:  python3 -m unittest discover -s tests -v"""
import json
import os
import shutil
import stat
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
from orca import providers, remote_state  # noqa: E402
from orca.reconcile import reconcile  # noqa: E402
from orca.server import serve  # noqa: E402
from orca.templates import build  # noqa: E402

SECRET = "hunter2-do-not-leak"


def fake_bin(tmp):
    """A bin folder whose `terraform` is tests/fake_terraform.py."""
    b = Path(tmp) / "bin"
    b.mkdir()
    t = b / "terraform"
    t.write_text(f"#!/bin/sh\nexec {sys.executable} {ROOT / 'tests' / 'fake_terraform.py'} \"$@\"\n")
    t.chmod(t.stat().st_mode | stat.S_IEXEC)
    return b


def tfstate(names):
    return json.dumps({"version": 4, "resources": [
        {"mode": "managed", "type": "aws_instance", "name": n,
         "instances": [{"attributes": {"id": "i-123", "password": SECRET}}]} for n in names]})


class Rules(unittest.TestCase):
    def test_normalize(self):
        ok = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state"}, "web", "eu-west-1")
        self.assertEqual(ok, {"type": "s3", "bucket": "acme-tf-state", "key": "orcastrator/web/terraform.tfstate",
                              "region": "eu-west-1", "kms_key_id": "", "encrypt": True, "use_lockfile": True})
        self.assertEqual(remote_state.normalize({"type": "local"}, "web"), {"type": "local"})
        self.assertEqual(remote_state.normalize(None, "web"), {"type": "local"})
        for bad in ({"type": "s3", "bucket": "Bad_Bucket"}, {"type": "s3", "bucket": "ab"},
                    {"type": "s3", "bucket": "good-bucket", "key": "../x.tfstate"},
                    {"type": "s3", "bucket": "good-bucket", "key": "state.json"},
                    {"type": "s3", "bucket": "good-bucket", "region": "mars-1"},
                    {"type": "s3", "bucket": "good-bucket", "kms_key_id": "not a key"},
                    {"type": "gcs"}):
            with self.assertRaises(ValueError, msg=bad):
                remote_state.normalize(bad, "web")
        kms = "arn:aws:kms:us-east-1:123456789012:key/0b6f8a2e-1c2d-4e5f-9a8b-7c6d5e4f3a2b"
        self.assertEqual(remote_state.normalize({"type": "s3", "bucket": "b-1x", "kms_key_id": kms}, "p")["kms_key_id"], kms)

    def test_generated_backend(self):
        g = build("web-server", "x")
        g["project"]["id"] = "x"
        g["settings"]["backend"] = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state"}, "x")
        hcl = providers.get("aws").generate(providers.strip_visual(g))["hcl"]
        self.assertIn('required_version = ">= 1.10"', hcl)
        for line in ('backend "s3" {', 'bucket       = "acme-tf-state"', "encrypt      = true", "use_lockfile = true",
                     'key          = "orcastrator/x/terraform.tfstate"'):
            self.assertIn(line, hcl)
        for bad in ("access_key", "secret_key", "dynamodb_table", "token"):
            self.assertNotIn(bad, hcl.split("provider")[0])
        g["settings"]["backend"] = {"type": "local"}
        hcl2 = providers.get("aws").generate(providers.strip_visual(g))["hcl"]
        self.assertNotIn("backend", hcl2)
        self.assertIn('required_version = ">= 1.6"', hcl2)

    def test_code_edit_maps_backend_back(self):
        g = build("web-server", "x")
        g["project"]["id"] = "x"
        g["settings"]["backend"] = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state"}, "x")
        hcl = providers.get("aws").generate(providers.strip_visual(g))["hcl"]
        r = reconcile(g, hcl.replace("acme-tf-state", "other-state"), merge=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["graph"]["settings"]["backend"]["bucket"], "other-state")
        self.assertFalse(r["graph"]["settings"].get("terraform_raw"))
        r = reconcile(g, hcl.replace("use_lockfile = true", "use_lockfile = false"), merge=False)
        self.assertTrue(r["graph"]["settings"].get("terraform_raw"), "a backend that turns locking off is kept verbatim")

    def test_version_check(self):
        self.assertFalse(remote_state.describe_tool("/x/terraform", "terraform", (1, 9, 8))["ok"])
        self.assertIn("1.11", remote_state.describe_tool("/x/terraform", "terraform", (1, 9, 8))["note"])
        self.assertTrue(remote_state.describe_tool("/x/terraform", "terraform", (1, 10, 0))["ok"])
        self.assertTrue(remote_state.describe_tool("/x/tofu", "tofu", (1, 10, 2))["ok"])
        self.assertFalse(remote_state.describe_tool("/x/tofu", "tofu", (1, 8, 0))["ok"])
        self.assertFalse(remote_state.describe_tool("/x/tofu", "tofu", None)["ok"])
        self.assertFalse(remote_state.tool_info(None)["ok"])

    def test_bucket_steps(self):
        cfg = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state", "region": "eu-west-2"}, "p")
        tf = remote_state.bucket_terraform(cfg)
        for must in ('status = "Enabled"', 'sse_algorithm = "aws:kms"', "block_public_acls       = true",
                     "restrict_public_buckets = true", "aws:SecureTransport", "prevent_destroy = true", "BucketOwnerEnforced"):
            self.assertIn(must, tf)
        cli = dict(remote_state.bucket_cli(cfg))
        self.assertIn("LocationConstraint=eu-west-2", cli["Create the bucket"])
        self.assertIn("Status=Enabled", cli["Turn on versioning"])
        self.assertIn("RestrictPublicBuckets=true", cli["Block all public access"])
        us = remote_state.normalize({"type": "s3", "bucket": "acme-tf-state", "region": "us-east-1"}, "p")
        self.assertNotIn("LocationConstraint", dict(remote_state.bucket_cli(us))["Create the bucket"])
        pol = json.dumps(remote_state.iam_policy(cfg))
        self.assertIn("orcastrator/p/terraform.tfstate.tflock", pol)
        self.assertNotIn('"s3:*"', pol)

    def test_backup(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(remote_state.backup(t))
            Path(t, "terraform.tfstate").write_text(tfstate(["a", "b"]))
            rec = remote_state.backup(t, "test")
            self.assertEqual(rec["resources"], 2)
            self.assertEqual(rec["files"]["terraform.tfstate"], remote_state.sha256(Path(t, "terraform.tfstate")))
            self.assertTrue(Path(t, "state-backups", rec["id"], "terraform.tfstate").is_file())
            self.assertNotIn(SECRET, json.dumps(remote_state.backups(t)))
            self.assertEqual(remote_state.backup(t)["id"][:15], rec["id"][:15])   # a second one gets its own folder


class Migration(unittest.TestCase):
    """The runner refuses to use S3 while the state is still local, migrates with a verified backup, and checks it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.env = dict(os.environ)
        os.environ["PATH"] = str(fake_bin(t)) + os.pathsep + os.environ["PATH"]
        os.environ["FAKE_TF_REMOTE"] = str(t / "remote")
        os.environ.pop("FAKE_TF_DROP", None)
        os.environ.pop("FAKE_TF_VERSION", None)
        self.httpd, self.app = serve("127.0.0.1", 0, t / "data")
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        g = self.app.store.create("web", build("web-server", "web"))
        self.pid = g["project"]["id"]
        self.wd = self.app.runner.workdir(self.pid)

    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close()
        os.environ.clear(); os.environ.update(self.env)
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api{path}", data,
                                     {"X-Orca-Token": self.app.token, "Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw.decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def wait(self):
        for _ in range(200):
            j = self.app.runner.latest(self.pid)
            if j and j.status != "running":
                return j, "\n".join(l["x"] for l in j.lines)
            time.sleep(0.05)
        self.fail("job did not finish")

    def run_action(self, action):
        g = self.app.store.load(self.pid)
        code, r = self.call("POST", f"/project/{self.pid}/run", {"graph": g, "action": action})
        self.assertEqual(code, 200, r)
        return self.wait()

    def use_s3(self):
        code, r = self.call("POST", f"/project/{self.pid}/state", {"backend": {"type": "s3", "bucket": "acme-tf-state"}})
        self.assertEqual(code, 200, r)
        return r

    def test_settings_are_checked_on_the_server(self):
        code, r = self.call("POST", f"/project/{self.pid}/state", {"backend": {"type": "s3", "bucket": "NOPE"}})
        self.assertEqual(code, 400)
        self.assertIn("Bucket name", r["error"])
        r = self.use_s3()
        self.assertEqual(r["settings"]["backend"]["use_lockfile"], True)
        self.assertTrue(r["state"]["tool"]["ok"])
        code, tf = self.call("GET", f"/project/{self.pid}/state/bucket.tf")
        self.assertEqual(code, 200)
        self.assertIn("aws_s3_bucket_versioning", tf)
        g = self.app.store.load(self.pid)
        g["settings"]["backend"] = {"type": "s3", "bucket": "Bad Bucket", "key": "x", "region": "us-east-1"}
        a = self.app.analyze(g)
        self.assertIn("backend_invalid", [i["code"] for i in a["issues"]])

    def test_fresh_project_uses_s3_directly(self):
        self.use_s3()
        job, log = self.run_action("plan")
        self.assertEqual(job.status, "ok", log)
        self.assertIn("supports S3 native locking", log)
        self.assertEqual(remote_state.read_mark(self.wd), "s3://acme-tf-state/orcastrator/web/terraform.tfstate@us-east-1")

    def test_old_terraform_is_refused(self):
        os.environ["FAKE_TF_VERSION"] = "1.9.8"
        self.use_s3()
        code, r = self.call("GET", f"/project/{self.pid}/state")
        self.assertFalse(r["tool"]["ok"])
        job, log = self.run_action("plan")
        self.assertEqual(job.status, "failed")
        self.assertIn("too old for S3 native locking", log)

    def test_migrate_with_backup(self):
        job, log = self.run_action("init")                       # local first
        self.assertEqual(job.status, "ok", log)
        (self.wd / "terraform.tfstate").write_text(tfstate(["web", "db"]))
        self.use_s3()
        code, st = self.call("GET", f"/project/{self.pid}/state")
        self.assertTrue(st["needs_migration"])
        self.assertNotIn(SECRET, json.dumps(st), "the State card never shows state contents")
        job, log = self.run_action("plan")
        self.assertEqual(job.status, "failed")
        self.assertIn("Migrate state", log, "planning against an empty bucket would recreate everything")
        code, r = self.call("POST", f"/project/{self.pid}/state/migrate")
        self.assertEqual(code, 200, r)
        job, log = self.wait()
        self.assertEqual(job.status, "ok", log)
        self.assertIn("checksums verified", log)
        self.assertIn("all 2 resource(s) are in the new state", log)
        self.assertNotIn(SECRET, log)
        self.assertFalse((self.wd / "terraform.tfstate").exists())
        b = remote_state.backups(self.wd)
        self.assertEqual(len(b), 1)
        self.assertTrue((self.wd / "state-backups" / b[0]["id"] / "terraform.tfstate").is_file())
        self.assertIn(SECRET, (self.wd / "state-backups" / b[0]["id"] / "terraform.tfstate").read_text(), "a real copy")
        job, log = self.run_action("plan")
        self.assertEqual(job.status, "ok", log)
        code, st = self.call("GET", f"/project/{self.pid}/state")
        self.assertFalse(st["needs_migration"])

    def test_migration_that_loses_a_resource_keeps_local_state(self):
        self.run_action("init")
        (self.wd / "terraform.tfstate").write_text(tfstate(["web", "db"]))
        self.use_s3()
        os.environ["FAKE_TF_DROP"] = "aws_instance.db"
        self.call("POST", f"/project/{self.pid}/state/migrate")
        job, log = self.wait()
        self.assertEqual(job.status, "failed")
        self.assertIn("missing: aws_instance.db", log)
        self.assertTrue((self.wd / "terraform.tfstate").exists(), "nothing removed when the check fails")

    def test_project_initialised_before_this_version(self):
        """No Orcastrator mark: Terraform's own .terraform record says the state is local, so the guard still works."""
        (self.wd / ".terraform").mkdir()
        (self.wd / ".terraform.lock.hcl").write_text("")
        (self.wd / "terraform.tfstate").write_text(tfstate(["web"]))
        self.use_s3()
        job, log = self.run_action("plan")
        self.assertEqual(job.status, "failed")
        self.assertIn("Migrate state", log)

    def test_manual_backup_route(self):
        code, r = self.call("POST", f"/project/{self.pid}/state/backup")
        self.assertEqual(code, 400)
        (self.wd / "terraform.tfstate").write_text(tfstate(["web"]))
        code, r = self.call("POST", f"/project/{self.pid}/state/backup")
        self.assertEqual(code, 200)
        self.assertEqual(r["backup"]["resources"], 1)
        self.assertNotIn(SECRET, json.dumps(r))


if __name__ == "__main__":
    unittest.main()
