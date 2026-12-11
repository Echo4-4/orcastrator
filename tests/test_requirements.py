"""Requirements checks, install hints and the /api/requirements route. Run:  python3 -m unittest discover -s tests -v"""
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orca import requirements as rq  # noqa: E402
from orca.server import serve  # noqa: E402


class Detect(unittest.TestCase):
    def test_families(self):
        P = rq.parse_os_release
        self.assertEqual(rq.family_of(P('ID=kali\nID_LIKE=debian\n')), "debian")
        self.assertEqual(rq.family_of(P('ID=ubuntu\nID_LIKE="debian"\n')), "debian")
        self.assertEqual(rq.family_of(P('ID=linuxmint\nID_LIKE="ubuntu debian"\n')), "debian")
        self.assertEqual(rq.family_of(P('ID=fedora\n')), "fedora")
        self.assertEqual(rq.family_of(P('ID=rocky\nID_LIKE="rhel centos fedora"\n')), "fedora")
        self.assertEqual(rq.family_of(P('ID=endeavouros\nID_LIKE=arch\n')), "arch")
        self.assertEqual(rq.family_of(P('ID=gentoo\n')), "linux")
        self.assertEqual(rq.family_of({}), "linux")

    def test_os_release_ignores_comments_and_quotes(self):
        d = rq.parse_os_release('# hi\nNAME="Kali GNU/Linux"\nID=kali\n')
        self.assertEqual(d, {"NAME": "Kali GNU/Linux", "ID": "kali"})


class Checks(unittest.TestCase):
    def test_compose_missing_when_docker_is_missing(self):
        with mock.patch("orca.requirements.shutil.which", return_value=None):
            found, _, detail = rq.c_compose(None)
        self.assertFalse(found)
        self.assertIn("Install Docker first", detail)

    def test_compose_found_and_missing(self):
        with mock.patch("orca.requirements.shutil.which", return_value="/usr/bin/docker"):
            with mock.patch("orca.requirements._run", return_value=(0, "Docker Compose version v2.29.7")):
                self.assertEqual(rq.c_compose(None), (True, "Docker Compose version v2.29.7", ""))
            with mock.patch("orca.requirements._run", return_value=(1, "docker: 'compose' is not a docker command.")):
                found, _, detail = rq.c_compose(None)
                self.assertFalse(found)
                self.assertIn("docker-compose", detail)   # the old standalone tool is called out

    def test_docker_access_tells_the_cases_apart(self):
        cases = {
            "permission denied while trying to connect to the Docker daemon socket": "not allowed",
            "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?": "not running",
        }
        with mock.patch("orca.requirements.shutil.which", return_value="/usr/bin/docker"):
            for out, want in cases.items():
                with mock.patch("orca.requirements._run", return_value=(1, out)):
                    found, _, detail = rq.c_docker_access(None)
                self.assertFalse(found)
                self.assertIn(want, detail)
            with mock.patch("orca.requirements._run", return_value=(0, "27.3.1")):
                self.assertTrue(rq.c_docker_access(None)[0])

    def test_ssh_needs_both_programs(self):
        have = {"ssh": "/usr/bin/ssh"}
        with mock.patch("orca.requirements.shutil.which", side_effect=lambda n: have.get(n)):
            found, _, detail = rq.c_ssh(None)
        self.assertFalse(found)
        self.assertIn("ssh-keygen", detail)

    def test_terraform_accepts_opentofu(self):
        with mock.patch("orca.requirements.shutil.which", side_effect=lambda n: "/usr/bin/tofu" if n == "tofu" else None):
            with mock.patch("orca.requirements._run", return_value=(0, "OpenTofu v1.8.0\non linux_amd64")):
                self.assertEqual(rq.c_terraform(None), (True, "OpenTofu v1.8.0", ""))

    def test_a_missing_program_does_not_raise(self):
        self.assertEqual(rq._run(["/no/such/program-xyz"])[0], None)


class Report(unittest.TestCase):
    def test_shape_and_every_missing_tool_says_how_to_get_it(self):
        d = rq.report(None)
        ids = [i["id"] for i in d["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        for want in ("terraform", "ssh", "git", "docker", "docker-access", "docker-compose"):
            self.assertIn(want, ids)
        s = d["summary"]
        self.assertEqual(s["found"] + sum(1 for i in d["items"] if not i["found"]), s["total"])
        for i in d["items"]:
            self.assertTrue(i["needed_for"], i["id"])
            ins = i["install"]
            # something to do: a command for some system, a manual route, a link or an action
            self.assertTrue(ins["commands"] or ins["other"] or ins["manual"] or ins["links"] or i["action"], i["id"])

    def test_commands_follow_the_detected_system(self):
        with mock.patch("orca.requirements.detect_system", return_value={"family": "arch", "name": "Arch"}):
            d = rq.report(None)
        git = next(i for i in d["items"] if i["id"] == "git")
        self.assertEqual(git["install"]["commands"], ["sudo pacman -S git"])
        self.assertIn("debian", git["install"]["other"])

    def test_a_crashing_check_becomes_a_missing_item(self):
        boom = dict(rq.ITEMS[0], check=lambda p: 1 / 0)
        with mock.patch.object(rq, "ITEMS", [boom]):
            d = rq.report(None)
        self.assertFalse(d["items"][0]["found"])
        self.assertIn("Could not check", d["items"][0]["detail"])


class Api(unittest.TestCase):
    def test_route_needs_the_token_and_returns_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            httpd, app = serve("127.0.0.1", 0, Path(tmp))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{httpd.server_address[1]}"
                try:
                    urllib.request.urlopen(base + "/api/requirements")
                    self.fail("no token should be refused")
                except urllib.error.HTTPError as e:
                    self.assertIn(e.code, (401, 403))
                req = urllib.request.Request(base + "/api/requirements", headers={"X-Orca-Token": app.token})
                with urllib.request.urlopen(req) as r:
                    d = json.load(r)
                self.assertIn("items", d)
                self.assertIn("system", d)
            finally:
                httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
