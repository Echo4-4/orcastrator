"""Project import and the offline export. Run:  python3 -m unittest discover -s tests -v

Terraform itself is not needed: the download job is tested with a small stand-in `terraform` script that writes the files a
real `terraform providers mirror` / `providers lock` would, and records the arguments it was given."""
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orca import offline  # noqa: E402
from orca.server import serve  # noqa: E402

HCL = 'terraform {\n  required_providers {\n    aws = {\n      source  = "hashicorp/aws"\n      version = "~> 6.0"\n    }\n  }\n}\n'


class OfflineModule(unittest.TestCase):
    def test_needed_providers(self):
        self.assertEqual(offline.needed_providers(HCL), {"hashicorp/aws"})
        one_line = 'terraform { required_providers { a = { source = "Registry.terraform.io/HashiCorp/aws" }  g = { source = "x.io/o/g" } } }'
        self.assertEqual(offline.needed_providers(one_line), {"hashicorp/aws", "x.io/o/g"})

    def test_module_source_is_not_a_provider(self):
        hcl = HCL + 'module "vpc" {\n  source = "terraform-aws-modules/vpc/aws"\n}\n'
        self.assertEqual(offline.needed_providers(hcl), {"hashicorp/aws"})
        self.assertTrue(offline.uses_modules(hcl))
        self.assertFalse(offline.uses_modules(HCL))

    def make(self, d, files=("registry.terraform.io/hashicorp/aws/terraform-provider-aws_6.0.0_linux_amd64.zip",)):
        d = Path(d)
        for f in files:
            (d / "providers" / f).parent.mkdir(parents=True, exist_ok=True)
            (d / "providers" / f).write_bytes(b"PK-fake")
        offline.write_meta(d, ["linux_amd64"], HCL)

    def test_check_ready(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ValueError, "not been downloaded"):
                offline.check_ready(t, HCL)
            self.make(t)
            self.assertEqual(offline.check_ready(t, HCL)["platforms"], ["linux_amd64"])
            other = HCL.replace("hashicorp/aws", "hashicorp/random")
            with self.assertRaisesRegex(ValueError, "hashicorp/random"):
                offline.check_ready(t, other)

    def test_build_zip(self):
        with tempfile.TemporaryDirectory() as t:
            self.make(t)
            (Path(t) / ".terraform.lock.hcl").write_text("# lock")
            out = offline.build_zip(t, "demo", HCL, '{"nodes": []}')
            with zipfile.ZipFile(out) as z:
                names = z.namelist()
                self.assertIn("demo-offline/main.tf", names)
                self.assertIn("demo-offline/demo.orca.json", names)
                self.assertIn("demo-offline/.terraform.lock.hcl", names)
                self.assertIn("demo-offline/init-offline.sh", names)
                self.assertIn("demo-offline/init-offline.bat", names)
                self.assertIn("demo-offline/README-OFFLINE.txt", names)
                self.assertTrue(any(n.startswith("demo-offline/providers/registry.terraform.io/hashicorp/aws/") for n in names))
                sh = z.getinfo("demo-offline/init-offline.sh")
                self.assertTrue((sh.external_attr >> 16) & stat.S_IXUSR)            # runnable after unzip
                self.assertIn(b"-plugin-dir", z.read("demo-offline/init-offline.sh"))
                self.assertIn(b"\r\n", z.read("demo-offline/init-offline.bat"))


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name) / "data")
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.tmp.cleanup()

    def call(self, method, path, body=None, raw=False):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Orca-Token": self.app.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                data = r.read()
                return r.status, (data if raw else json.loads(data))
        except urllib.error.HTTPError as e:
            data = e.read()
            return e.code, (data if raw else json.loads(data))

    def new_project(self, name="demo", template="blank"):
        code, r = self.call("POST", "/projects", {"name": name, "template": template})
        self.assertEqual(code, 200, r)
        return r["graph"]["project"]["id"], r["graph"]

    def web_template(self):
        for t in self.call("GET", "/state")[1]["templates"]:
            if t.get("provider") in ("aws", "*") and t["id"] != "blank":
                return t["id"]
        return "blank"

    # ---- import
    def test_import_diagram_round_trip(self):
        pid, g = self.new_project("rt", self.web_template())
        code, exp = self.call("GET", f"/project/{pid}/export?kind=json", raw=True)
        self.assertEqual(code, 200)
        code, r = self.call("POST", "/projects/import", {"kind": "orca", "text": exp.decode()})
        self.assertEqual(code, 200, r)
        self.assertNotEqual(r["id"], pid)                                       # a NEW project, the old one is untouched
        self.assertEqual(len(r["graph"]["nodes"]), len(g["nodes"]))
        self.assertEqual(r["graph"]["settings"]["provider"], "aws")
        self.assertEqual({n["id"] for n in r["graph"]["nodes"]}, {n["id"] for n in g["nodes"]})   # layout and ids preserved
        self.assertEqual(self.call("GET", f"/project/{r['id']}")[1]["graph"]["project"]["id"], r["id"])
        self.assertIn(r["id"], [p["id"] for p in self.call("GET", "/state")[1]["projects"]])

    def test_import_name_override_and_bad_files(self):
        pid, _ = self.new_project("named")
        _, exp = self.call("GET", f"/project/{pid}/export?kind=json", raw=True)
        code, r = self.call("POST", "/projects/import", {"kind": "orca", "text": exp.decode(), "name": "Other name"})
        self.assertEqual((code, r["graph"]["project"]["name"], r["id"]), (200, "Other name", "other-name"))
        bad = [({"kind": "orca", "text": "not json"}, "valid JSON"),
               ({"kind": "orca", "text": "[]"}, "not an Orcastrator"),
               ({"kind": "orca", "text": '{"nodes": [{"id": 1}]}'}, "without an id"),
               ({"kind": "orca", "text": '{"nodes": [], "settings": {"provider": "nope"}}'}, "does not know"),
               ({"kind": "orca", "text": ""}, "empty"),
               ({"kind": "exe", "text": "x"}, "unknown file kind")]
        for body, msg in bad:
            code, r = self.call("POST", "/projects/import", body)
            self.assertEqual(code, 400, body)
            self.assertIn(msg, r["error"])

    def test_import_terraform(self):
        pid, g = self.new_project("tfsrc", self.web_template())
        _, hcl = self.call("GET", f"/project/{pid}/export?kind=tf", raw=True)
        code, r = self.call("POST", "/projects/import", {"kind": "tf", "text": hcl.decode(), "name": "from-tf"})
        self.assertEqual(code, 200, r)
        self.assertEqual(r["id"], "from-tf")
        self.assertGreaterEqual(len(r["graph"]["nodes"]), 1)
        self.assertIn("resource(s) drawn", r["note"])
        before = len(self.call("GET", "/state")[1]["projects"])
        code, r = self.call("POST", "/projects/import", {"kind": "tf", "text": 'resource "aws_vpc" "x" {'})
        self.assertEqual(code, 400)
        self.assertIn("Could not read that Terraform", r["error"])
        self.assertEqual(len(self.call("GET", "/state")[1]["projects"]), before)       # nothing half-made is left behind

    # ---- offline
    def test_offline_status_and_export_before_prepare(self):
        pid, _ = self.new_project("off1")
        code, st = self.call("GET", f"/project/{pid}/offline")
        self.assertEqual(code, 200)
        self.assertFalse(st["ready"])
        self.assertIn("hashicorp/aws", st["providers"])
        self.assertIn(st["this"], [p["id"] for p in st["platforms"]])
        code, r = self.call("GET", f"/project/{pid}/export?kind=offline")
        self.assertEqual(code, 400)
        self.assertIn("not been downloaded", r["error"])
        code, r = self.call("POST", f"/project/{pid}/offline", {"graph": self.call("GET", f"/project/{pid}")[1]["graph"], "platforms": []})
        self.assertEqual(code, 400)

    @unittest.skipIf(sys.platform == "win32", "the stand-in terraform is a shell script")
    def test_offline_job_end_to_end_with_stand_in_terraform(self):
        pid, g = self.new_project("off2", self.web_template())
        bindir, log = Path(self.tmp.name) / "bin", Path(self.tmp.name) / "tf.log"
        bindir.mkdir(exist_ok=True)
        fake = bindir / "terraform"
        fake.write_text('#!/bin/sh\necho "$@" >> "$FAKE_TF_LOG"\n'
                        'if [ "$1" = providers ] && [ "$2" = mirror ]; then\n  for last; do :; done\n'
                        '  d="$last/registry.terraform.io/hashicorp/aws"; mkdir -p "$d"\n'
                        '  echo fake > "$d/terraform-provider-aws_6.0.0_linux_amd64.zip"; echo "{}" > "$d/index.json"; exit 0\nfi\n'
                        'if [ "$1" = providers ] && [ "$2" = lock ]; then echo "# lock" > .terraform.lock.hcl; exit 0; fi\nexit 0\n')
        fake.chmod(0o755)
        old = dict(os.environ)
        os.environ.update(PATH=f"{bindir}{os.pathsep}{old['PATH']}", FAKE_TF_LOG=str(log))
        try:
            code, r = self.call("POST", f"/project/{pid}/offline", {"graph": g, "platforms": ["linux_amd64", "windows_amd64", "bogus"]})
            self.assertEqual(code, 200, r)
            for _ in range(100):
                j = self.call("GET", f"/project/{pid}/job?since=0")[1]["job"]
                if j["status"] != "running":
                    break
                time.sleep(0.1)
            self.assertEqual(j["status"], "ok", j["lines"])
            calls = log.read_text()
            self.assertIn("providers mirror -platform=windows_amd64 -platform=linux_amd64 providers", calls)   # "bogus" was dropped
            self.assertIn("providers lock -fs-mirror=providers -platform=windows_amd64 -platform=linux_amd64", calls)
            code, st = self.call("GET", f"/project/{pid}/offline")
            self.assertTrue(st["ready"], st)
            self.assertEqual(st["meta"]["platforms"], ["windows_amd64", "linux_amd64"])
            code, data = self.call("GET", f"/project/{pid}/export?kind=offline", raw=True)
            self.assertEqual(code, 200)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                self.assertIn(f"{pid}-offline/main.tf", names)
                self.assertIn(f"{pid}-offline/.terraform.lock.hcl", names)
                self.assertTrue(any(n.endswith("terraform-provider-aws_6.0.0_linux_amd64.zip") for n in names))
                self.assertIn("Linux (x86-64)", z.read(f"{pid}-offline/README-OFFLINE.txt").decode())
            tmp_zip = self.app.runner.offline_dir(pid) / "bundle.zip"
            for _ in range(50):                                          # the server removes it just after the last byte is sent
                if not tmp_zip.exists():
                    break
                time.sleep(0.05)
            self.assertFalse(tmp_zip.exists())                           # the big temporary copy is removed
            # changing the diagram so it needs another provider makes the download stale
            g2 = self.call("GET", f"/project/{pid}")[1]["graph"]
            g2["settings"]["terraform_raw"] = True
            g2["raw_blocks"].append({"kind": "terraform", "text": HCL.replace("hashicorp/aws", "hashicorp/random")})
            self.call("PUT", f"/project/{pid}", g2)
            self.assertEqual(self.call("GET", f"/project/{pid}/export?kind=offline", raw=True)[0], 400)
        finally:
            os.environ.clear(); os.environ.update(old)

    def test_import_the_exports_back(self):
        """What Export > zip produces can be imported: the .orca.json inside is what the browser picks."""
        pid, g = self.new_project("zipsrc", self.web_template())
        _, z = self.call("GET", f"/project/{pid}/export?kind=zip", raw=True)
        with zipfile.ZipFile(io.BytesIO(z)) as zf:
            js = [n for n in zf.namelist() if n.endswith(".orca.json")]
            self.assertEqual(len(js), 1)
            code, r = self.call("POST", "/projects/import", {"kind": "orca", "text": zf.read(js[0]).decode()})
        self.assertEqual((code, len(r["graph"]["nodes"])), (200, len(g["nodes"])))


if __name__ == "__main__":
    unittest.main()
