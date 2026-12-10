"""Servers backend: discovery from Terraform state, settings checks, ssh jobs (with a fake `ssh` on PATH), Orca registration,
and the Install Docker option round-tripping through generated HCL. Run:  python3 -m unittest discover -s tests -v"""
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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orca import providers, templates  # noqa: E402
from orca.server import serve  # noqa: E402

FAKE_SSH = r"""#!/bin/bash
# stands in for ssh: skips options, ignores user@host, runs the command on this machine (never installs anything)
while [ $# -gt 0 ]; do
  case "$1" in -o|-i) shift 2;; -*) shift;; *) shift; break;; esac
done
echo "$FAKE_SSH_LOG" >/dev/null
if [ "$*" = "bash -s" ]; then echo "FAKE-STDIN-BEGIN"; cat; echo "FAKE-STDIN-END"; exit 0; fi
exec bash -c "$*"
"""


def wait_job(app, jid, secs=10):
    end = time.time() + secs
    while time.time() < end:
        v = app.servers.job(jid)
        if v["status"] != "running":
            return v
        time.sleep(0.05)
    raise AssertionError("job did not finish")


class Servers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        bindir = Path(cls.tmp.name) / "bin"
        bindir.mkdir()
        (bindir / "ssh").write_text(FAKE_SSH)
        (bindir / "ssh").chmod(0o755)
        cls.old_path = os.environ["PATH"]
        os.environ["PATH"] = f"{bindir}:{cls.old_path}"
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name) / "data")
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        g = templates.build("web-server", "Demo", "aws")
        cls.inst = next(n for n in g["nodes"] if n["type"] == "aws_instance")
        cls.inst["attrs"]["install_docker"] = True
        cls.pid = cls.app.store.create("Demo", g)["project"]["id"]

    @classmethod
    def tearDownClass(cls):
        os.environ["PATH"] = cls.old_path
        cls.httpd.shutdown()
        cls.tmp.cleanup()

    def state(self, ip="127.0.0.1"):
        d = self.app.runner.workdir(self.pid)
        (d / "terraform.tfstate").write_text(json.dumps({"resources": [{
            "mode": "managed", "type": "aws_instance", "name": self.inst["name"],
            "instances": [{"attributes": {"id": "i-0abc", "public_ip": ip, "public_dns": "ec2.example", "private_ip": "10.0.1.5",
                                          "instance_state": "running", "key_name": "mykey"}}]}]}))

    def api(self, method, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Orca-Token": self.app.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_unapplied_server_has_no_address(self):
        d = self.app.runner.workdir(self.pid) / "terraform.tfstate"
        d.unlink(missing_ok=True)
        s = self.app.servers.get(self.pid, self.inst["name"])
        self.assertFalse(s["applied"]); self.assertFalse(s["can_connect"]); self.assertTrue(s["wants_docker"])
        with self.assertRaises(RuntimeError):
            self.app.servers.check(self.pid, self.inst["name"])

    def test_discovery_reads_state(self):
        self.state()
        rows = [s for s in self.app.servers.list() if s["pid"] == self.pid]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertTrue(r["applied"] and r["can_connect"])
        self.assertEqual((r["ip"], r["state"], r["instance_id"], r["user"]), ("127.0.0.1", "running", "i-0abc", "ec2-user"))

    def test_settings_are_checked(self):
        n = self.inst["name"]
        for bad in ({"user": "Bad User"}, {"user": "root; rm"}, {"host": "-oProxyCommand=x"}, {"key": "/no/such/key.pem"}, {"key": "relative.pem"}):
            with self.assertRaises(ValueError, msg=bad):
                self.app.servers.set_settings(self.pid, n, bad)
        key = Path(self.tmp.name) / "k.pem"
        key.write_text("x")
        out = self.app.servers.set_settings(self.pid, n, {"user": "ubuntu", "key": str(key)})
        self.assertEqual((out["user"], out["key"]), ("ubuntu", str(key)))
        self.app.servers.set_settings(self.pid, n, {})          # back to defaults

    def test_check_and_run(self):
        self.state()
        n = self.inst["name"]
        c = self.app.servers.check(self.pid, n)
        self.assertTrue(c["reachable"])
        self.assertIn("docker", c)
        v = wait_job(self.app, self.app.servers.run(self.pid, n, "echo hello-from-server").id)
        self.assertEqual(v["status"], "ok")
        self.assertIn("hello-from-server", [l["x"] for l in v["lines"]])
        v = wait_job(self.app, self.app.servers.run(self.pid, n, "exit 7").id)
        self.assertEqual(v["status"], "failed")

    def test_install_docker_sends_the_script(self):
        self.state()
        v = wait_job(self.app, self.app.servers.install_docker(self.pid, self.inst["name"]).id)
        text = "\n".join(l["x"] for l in v["lines"])
        self.assertEqual(v["status"], "ok")
        self.assertIn("FAKE-STDIN-BEGIN", text); self.assertIn("systemctl enable --now docker", text)

    def test_errors_and_http(self):
        self.state()
        n = self.inst["name"]
        code, body = self.api("GET", "/api/servers")
        self.assertEqual(code, 200); self.assertTrue(any(s["pid"] == self.pid for s in body["servers"]))
        self.assertEqual(self.api("POST", f"/api/servers/{self.pid}/{n}/run", {"cmd": "  "})[0], 400)
        self.assertEqual(self.api("POST", f"/api/servers/{self.pid}/{n}/run", {"cmd": "x" * 5000})[0], 400)
        self.assertEqual(self.api("GET", f"/api/servers/{self.pid}/nope")[0], 404)
        self.assertEqual(self.api("GET", f"/api/servers/no-such-project/{n}")[0], 404)
        self.assertEqual(self.api("POST", f"/api/servers/no-such-project/{n}/check")[0], 404)
        self.assertEqual(self.api("GET", "/api/servers/job?id=nope")[0], 404)
        code, body = self.api("POST", f"/api/servers/{self.pid}/{n}/run", {"cmd": "echo via-http"})
        self.assertEqual(code, 200)
        v = wait_job(self.app, body["job"]["id"])
        self.assertIn("via-http", [l["x"] for l in v["lines"]])
        # Orca registration needs the panel to be running
        code, body = self.api("POST", f"/api/servers/{self.pid}/{n}/orca")
        self.assertEqual(code, 409); self.assertIn("Orca", body["error"] if "error" in body else json.dumps(body))

    @unittest.skipUnless(shutil.which("ssh-keygen"), "needs ssh-keygen")
    def test_new_key_pair_is_made_here_and_stays_private(self):
        g = templates.build("web-server", "Keys", "aws")
        pid = self.app.store.create("Keys", g)["project"]["id"]
        g = self.app.store.load(pid)
        inst = next(n for n in g["nodes"] if n["type"] == "aws_instance")
        inst["attrs"]["new_key"] = True
        code, out = self.api("PUT", f"/api/project/{pid}", g)
        self.assertEqual(code, 200)
        pub = out["patch"][inst["id"]]["public_key"]
        self.assertTrue(pub.startswith("ssh-ed25519 "))
        hcl = out["analysis"]["hcl"]
        self.assertIn(f'key_name   = "{pid}-{inst["name"]}"', hcl); self.assertIn(pub, hcl)
        self.assertNotIn("PRIVATE KEY", hcl)
        # the private half is on disk, owner-only, and nowhere in the project's files
        key = self.app.servers.key_path(f"{pid}-{inst['name']}")
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(key.parent.stat().st_mode), 0o700)
        for f in self.app.store.dir(pid).rglob("*"):
            if f.is_file():
                self.assertNotIn("PRIVATE KEY", f.read_text(errors="ignore"), str(f))
        # saving again makes no new key; the server page links the key and offers it for download
        g2 = self.app.store.load(pid)
        code, out2 = self.api("PUT", f"/api/project/{pid}", g2)
        self.assertEqual(out2["patch"], {})
        s = self.app.servers.get(pid, inst["name"])
        self.assertTrue(s["key_made"]); self.assertEqual(s["key"], str(key))
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/servers/{pid}/{inst['name']}/key", headers={"X-Orca-Token": self.app.token})
        with urllib.request.urlopen(req) as r:
            self.assertIn(b"BEGIN OPENSSH PRIVATE KEY", r.read())
        # no key was made for a server that did not ask for one
        self.assertEqual(self.api("GET", f"/api/servers/{self.pid}/{self.inst['name']}/key")[0], 404)
        # your own public key is kept as given, and no .pem is made
        inst["attrs"].update(new_key=True, public_key="ssh-ed25519 AAAAmine me@laptop")
        inst["name"] = "other"
        g3 = {**g2, "nodes": [{**n, "attrs": dict(n["attrs"])} for n in g2["nodes"]]}
        for n in g3["nodes"]:
            if n["type"] == "aws_instance":
                n["name"] = "other"; n["attrs"]["public_key"] = "ssh-ed25519 AAAAmine me@laptop"
        code, out3 = self.api("PUT", f"/api/project/{pid}", g3)
        self.assertEqual(out3["patch"], {})
        self.assertFalse(self.app.servers.key_path(f"{pid}-other").exists())

    def test_install_docker_option_round_trips(self):
        aws = providers.get("aws")
        g = templates.build("web-server", "t", "aws")
        inst = next(n for n in g["nodes"] if n["type"] == "aws_instance")
        inst["attrs"]["install_docker"] = True
        hcl = aws.generate(providers.strip_visual(g))["hcl"]
        self.assertIn("orcastrator:install-docker", hcl)
        back = next(n for n in aws.parse(hcl).nodes if n["type"] == "aws_instance")
        self.assertTrue(back["attrs"].get("install_docker"))
        self.assertNotIn("user_data", back["attrs"])
        inst["attrs"]["install_docker"] = False
        self.assertNotIn("install-docker", aws.generate(providers.strip_visual(g))["hcl"])
        inst["attrs"].update(install_docker=True, user_data="#!/bin/bash\necho mine")
        hcl2 = aws.generate(providers.strip_visual(g))["hcl"]
        self.assertIn("echo mine", hcl2); self.assertNotIn("install-docker", hcl2)     # your own script wins


if __name__ == "__main__":
    unittest.main()
