"""Phase 4: policies. Levels per rule, the defaults, enforcement on the server (diagram, saved plan, apply) and in the
workflow, overrides with recorded reasons, and Checkov / Trivy (faked) when installed.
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
from orca import gitops, policy  # noqa: E402
from orca.server import serve  # noqa: E402
from orca.templates import build  # noqa: E402

FAKE_TF = ROOT / "tests" / "fake_terraform.py"


def open_ssh(g):
    """Open SSH to the internet on the first security group of the graph."""
    sg = next(n for n in g["nodes"] if n["type"] == "aws_security_group")
    sg["attrs"]["ingress"] = [{"protocol": "tcp", "from_port": 22, "to_port": 22, "cidr": "0.0.0.0/0", "description": "ssh"}]
    return sg["id"]


class Rules(unittest.TestCase):
    def test_every_provider_warning_has_a_rule(self):
        src = (ROOT / "orca/providers/aws.py").read_text()
        import re
        codes = set(re.findall(r'"warn", "([a-z_0-9]+)"', src))
        self.assertEqual(codes - set(policy.RULES), set(), "every existing warning can be set to off, warn or block")

    def test_defaults(self):
        lv = policy.levels(None)
        for code in ("open_admin", "db_public", "db_plain", "ebs_plain"):
            self.assertEqual(lv[code], "block")
        self.assertEqual(lv["imdsv1"], "warn")

    def test_apply_grades_issues(self):
        issues = [{"node": "n1", "sev": "warn", "code": "open_admin", "msg": "SSH open."},
                  {"node": "n2", "sev": "warn", "code": "imdsv1", "msg": "IMDSv1."},
                  {"node": "n3", "sev": "error", "code": "bad_cidr", "msg": "Bad."}]
        out = policy.apply(issues, None)
        self.assertEqual([i["sev"] for i in out], ["error", "warn", "error"])
        self.assertIn("Blocked by the project's policy", out[0]["msg"])
        out = policy.apply(issues, {"levels": {"open_admin": "warn", "imdsv1": "off"}})
        self.assertEqual([i["code"] for i in out], ["open_admin", "bad_cidr"])
        self.assertEqual(out[0]["sev"], "warn")
        ov = {"rule": "open_admin", "target": "n1", "reason": "Bastion for the on-call team, IP rotated daily"}
        out = policy.apply(issues, {"overrides": [ov]})
        self.assertEqual(out[0]["sev"], "warn")
        self.assertEqual(out[0]["policy"], "override")
        out = policy.apply(issues, {"overrides": [dict(ov, reason="short")]})
        self.assertEqual(out[0]["sev"], "error", "an override without a real reason does not count")

    def test_new_override_needs_a_reason(self):
        with self.assertRaises(ValueError):
            policy.new_override({"rule": "open_admin", "target": "n1", "reason": "ok"}, "me")
        with self.assertRaises(ValueError):
            policy.new_override({"rule": "nope", "target": "n1", "reason": "a good long reason"}, "me")
        o = policy.new_override({"rule": "open_admin", "target": "n1", "reason": "  a   good long reason "}, "me")
        self.assertEqual((o["reason"], o["by"]), ("a good long reason", "me"))

    def test_plan_check(self):
        plan = {"resource_changes": [
            {"address": "aws_security_group.raw", "mode": "managed", "type": "aws_security_group", "name": "raw",
             "change": {"actions": ["create"], "after": {"ingress": [{"protocol": "tcp", "from_port": 0, "to_port": 65535,
                                                                       "cidr_blocks": ["0.0.0.0/0"]}]}}},
            {"address": "aws_db_instance.d", "mode": "managed", "type": "aws_db_instance", "name": "d",
             "change": {"actions": ["update"], "after": {"publicly_accessible": True, "storage_encrypted": False}}},
            {"address": "aws_ebs_volume.gone", "mode": "managed", "type": "aws_ebs_volume", "name": "gone",
             "change": {"actions": ["delete"], "before": {"encrypted": False}, "after": None}}]}
        r = policy.check_plan(plan, None)
        self.assertEqual(sorted(f["rule"] for f in r["blocked"]), ["db_plain", "db_public", "open_admin", "open_admin"])
        r = policy.check_plan(plan, {"levels": {"db_public": "off", "db_plain": "warn", "open_admin": "block"},
                                     "overrides": [{"rule": "open_admin", "target": "*", "reason": "lab account, no data in it"}]})
        self.assertEqual(r["blocked"], [])
        self.assertEqual([f["rule"] for f in r["warned"]], ["db_plain"])
        self.assertEqual(len(r["overridden"]), 2)


class Workflow(unittest.TestCase):
    def project(self, pol=None):
        g = build("web-server", "Shop")
        g["project"]["id"] = "shop"
        g["settings"]["backend"] = {"type": "s3", "bucket": "acme-tf-state", "key": "orcastrator/shop/terraform.tfstate",
                                    "region": "us-east-1", "encrypt": True, "use_lockfile": True}
        if pol:
            g["settings"]["policy"] = pol
        cfg = gitops.normalize({"repo": "acme/infra", "plan_role": "arn:aws:iam::123456789012:role/p",
                                "apply_role": "arn:aws:iam::123456789012:role/a"}, "shop")
        return g, cfg

    def test_policy_runs_in_plan_and_before_apply(self):
        g, cfg = self.project()
        wf = gitops.workflow(g, cfg)
        plan = wf.split("\n  plan:\n", 1)[1].split("\n\n", 1)[0]
        apply = wf.split("\n  apply:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("policy \"$GITHUB_WORKSPACE/$ORCA_DIR\" plan.json", plan)
        self.assertIn("policy \"$GITHUB_WORKSPACE/$ORCA_DIR\" plan.json", apply)
        self.assertLess(apply.index("policy \"$GITHUB_WORKSPACE/$ORCA_DIR\" plan.json"), apply.index("terraform apply"))
        self.assertNotIn("checkov", wf.lower(), "scanners only when the project turns them on")

    def test_scanners_in_the_check_job(self):
        g, cfg = self.project({"scanners": {"checkov": "block", "trivy": "warn"}})
        check = gitops.workflow(g, cfg).split("\n  check:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("checkov -d . --framework terraform --quiet --compact\n", check + "\n", "block: no --soft-fail")
        self.assertIn("config --exit-code 0", check, "warn: trivy never fails the job")
        self.assertNotIn("id-token", check)

    def test_repo_policy_file_matches_server(self):
        sg = "n_sg"
        g, cfg = self.project({"levels": {"imdsv1": "block"},
                               "overrides": [{"id": "ov1", "rule": "open_admin", "target": sg, "reason": "bastion, see ticket 42", "by": "me"}]})
        meta = gitops.project_meta(g, cfg, {"addr_map": {"aws_security_group.web": sg}})
        self.assertEqual(meta["policy"]["levels"]["imdsv1"], "block")
        self.assertEqual(meta["policy"]["levels"]["open_admin"], "block")
        self.assertEqual(meta["policy"]["overrides"][0]["addresses"], ["aws_security_group.web"])
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / ".orcastrator.json").write_text(json.dumps(meta))
            plan = {"resource_changes": [
                {"address": "aws_security_group.web", "mode": "managed", "type": "aws_security_group", "name": "web",
                 "change": {"actions": ["create"], "after": {"ingress": [{"protocol": "tcp", "from_port": 22, "to_port": 22, "cidr_blocks": ["0.0.0.0/0"]}]}}},
                {"address": "aws_instance.app", "mode": "managed", "type": "aws_instance", "name": "app",
                 "change": {"actions": ["create"], "after": {"metadata_options": [{"http_tokens": "optional"}]}}}]}
            (Path(t) / "plan.json").write_text(json.dumps({"resource_changes": [dict(rc, change=dict(rc["change"], before=None)) for rc in plan["resource_changes"]]}))
            r = subprocess.run([sys.executable, str(ROOT / "orca/ci/ci.py"), "policy", t, str(Path(t) / "plan.json")], capture_output=True, text=True,
                               env={k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"})
            self.assertNotEqual(r.returncode, 0, "imdsv1 is blocked by this project's policy")
            self.assertIn("allowed by override", r.stdout)
            self.assertIn("aws_instance.app", r.stdout)


class Server(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.bin = t / "bin"
        self.bin.mkdir()
        tf = self.bin / "terraform"
        tf.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE_TF} \"$@\"\n")
        tf.chmod(tf.stat().st_mode | stat.S_IEXEC)
        self.env = {k: os.environ.get(k) for k in ("PATH", "FAKE_TF_LOG", "FAKE_TF_PLAN_JSON")}
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        os.environ["FAKE_TF_LOG"] = str(t / "tf.log")
        self.httpd, self.app = serve("127.0.0.1", 0, t / "data")
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.pid = self.app.store.create("shop", build("web-server", "shop"))["project"]["id"]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for k, v in self.env.items():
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

    def wait(self):
        for _ in range(200):
            code, r = self.call("GET", f"/project/{self.pid}/job")
            if r.get("job", {}).get("status") not in ("running", "queued"):
                return r["job"]
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_blocked_diagram_cannot_plan_and_saving_cannot_weaken_policy(self):
        code, r = self.call("GET", f"/project/{self.pid}")
        g = r["graph"]
        sg = open_ssh(g)
        code, r = self.call("PUT", f"/project/{self.pid}", g)
        self.assertEqual(code, 200)
        self.assertEqual(r["analysis"]["errors"], 1)
        code, r = self.call("POST", f"/project/{self.pid}/run", {"graph": g, "action": "plan"})
        self.assertEqual(code, 409)
        # a page (or anyone with the token) cannot turn the rule off by saving a diagram with its own policy
        g["settings"]["policy"] = {"levels": {"open_admin": "off"}}
        code, r = self.call("PUT", f"/project/{self.pid}", g)
        self.assertEqual(r["analysis"]["errors"], 1)
        code, r = self.call("POST", f"/project/{self.pid}/run", {"graph": g, "action": "plan"})
        self.assertEqual(code, 409)
        self.assertNotIn("policy", self.app.store.load(self.pid)["settings"])
        # lowering a level needs a reason, which is recorded
        code, r = self.call("POST", f"/project/{self.pid}/policy", {"levels": {"open_admin": "warn"}})
        self.assertEqual(code, 400)
        self.assertIn("reason", r["error"])
        code, r = self.call("POST", f"/project/{self.pid}/policy", {"levels": {"open_admin": "bogus"}, "reason": "x" * 20})
        self.assertEqual(code, 400)
        code, r = self.call("POST", f"/project/{self.pid}/policy", {"levels": {"open_admin": "warn"}, "reason": "Dev account only, no data"})
        self.assertEqual(code, 200)
        self.assertEqual(r["errors"], 0)
        self.assertEqual(r["log"][0]["changes"], {"open_admin": ["block", "warn"]})
        self.assertEqual(r["log"][0]["reason"], "Dev account only, no data")
        # raising a level needs no reason
        code, r = self.call("POST", f"/project/{self.pid}/policy", {"levels": {"open_admin": "block", "imdsv1": "block"}})
        self.assertEqual(code, 200)
        self.assertEqual(r["errors"], 1)
        self.assertEqual((r["levels"]["open_admin"], r["levels"]["imdsv1"]), ("block", "block"))
        self.assertEqual(sg, next(f["node"] for f in r["findings"] if f["code"] == "open_admin"))

    def test_override_with_reason_then_revoke(self):
        code, r = self.call("GET", f"/project/{self.pid}")
        g = r["graph"]
        sg = open_ssh(g)
        self.call("PUT", f"/project/{self.pid}", g)
        code, r = self.call("POST", f"/project/{self.pid}/policy/override", {"rule": "open_admin", "target": sg, "reason": "too short"[:5]})
        self.assertEqual(code, 400)
        code, r = self.call("POST", f"/project/{self.pid}/policy/override", {"rule": "open_admin", "target": sg, "reason": "Bastion host, port knocking"})
        self.assertEqual(code, 200)
        self.assertEqual(r["errors"], 0)
        oid = r["overrides"][0]["id"]
        code, r = self.call("POST", f"/project/{self.pid}/run", {"graph": g, "action": "plan"})
        self.assertEqual(code, 200)
        self.wait()
        code, r = self.call("POST", f"/project/{self.pid}/policy/override/{oid}/revoke", {})
        self.assertEqual(code, 200)
        self.assertEqual(r["errors"], 1)
        self.assertEqual([x["event"] for x in r["log"]], ["revoke", "override"])
        log = (self.app.store.dir(self.pid) / "policy-log.jsonl").read_text().splitlines()
        self.assertEqual(len(log), 2, "append-only: one line per change")

    def test_plan_level_policy_blocks_apply(self):
        """Raw HCL the diagram cannot check is caught in the plan, and apply refuses it."""
        plan = {"resource_changes": [{"address": "aws_db_instance.raw", "mode": "managed", "type": "aws_db_instance", "name": "raw",
                                      "change": {"actions": ["create"], "before": None, "after": {"publicly_accessible": True}}}]}
        os.environ["FAKE_TF_PLAN_JSON"] = json.dumps(plan)
        code, r = self.call("GET", f"/project/{self.pid}")
        g = r["graph"]
        code, r = self.call("POST", f"/project/{self.pid}/run", {"graph": g, "action": "plan"})
        self.assertEqual(code, 200, r)
        job = self.wait()
        text = "\n".join(l["x"] for l in job["lines"])
        self.assertIn("Blocked by policy: aws_db_instance.raw", text)
        code, r = self.call("POST", f"/project/{self.pid}/run", {"graph": g, "action": "apply"})
        self.assertEqual(code, 200)
        job = self.wait()
        self.assertEqual(job["status"], "failed")
        self.assertIn("Apply refused", "\n".join(l["x"] for l in job["lines"]))
        self.assertNotIn("apply", [l.split()[0] for l in Path(os.environ["FAKE_TF_LOG"]).read_text().splitlines() if l.strip()])

    def test_scanners_when_installed(self):
        code, r = self.call("POST", f"/project/{self.pid}/policy/scan", {})
        self.assertEqual(code, 200)
        self.assertEqual(r["findings"], [])
        self.assertTrue(all("not installed" in n for n in r["notes"]))
        ck = self.bin / "checkov"
        ck.write_text("#!/bin/sh\necho '{\"results\":{\"failed_checks\":[{\"check_id\":\"CKV_AWS_8\",\"check_name\":\"EBS encrypted\","
                      "\"resource\":\"aws_instance.web\",\"severity\":null,\"file_path\":\"/tmp/x/main.tf\"}]}}'\nexit 1\n")
        tv = self.bin / "trivy"
        tv.write_text("#!/bin/sh\necho '{\"Results\":[{\"Target\":\"main.tf\",\"Misconfigurations\":[{\"ID\":\"AVD-AWS-0028\",\"Title\":\"IMDS\","
                      "\"Severity\":\"HIGH\",\"Status\":\"FAIL\",\"CauseMetadata\":{\"Resource\":\"aws_instance.web\"}}]}]}'\n")
        for f in (ck, tv):
            f.chmod(f.stat().st_mode | stat.S_IEXEC)
        self.call("POST", f"/project/{self.pid}/policy", {"scanners": {"checkov": "block", "trivy": "warn"}})
        code, r = self.call("POST", f"/project/{self.pid}/policy/scan", {})
        self.assertEqual([(f["scanner"], f["id"], f["level"]) for f in r["findings"]],
                         [("checkov", "CKV_AWS_8", "block"), ("trivy", "AVD-AWS-0028", "warn")])
        self.assertEqual(r["blocked"], 1)
        self.assertNotIn("/tmp/x", json.dumps(r))


if __name__ == "__main__":
    unittest.main()
