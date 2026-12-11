"""Page addresses (/loom, /aws/<project>/<tab>, ...) all serve the app; anything else is 404. Run:  python3 -m unittest discover -s tests -v"""
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orca.server import serve  # noqa: E402


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app = serve("127.0.0.1", 0, Path(cls.tmp.name))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.tmp.cleanup()

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_pages_serve_the_app_with_a_token(self):
        for p in ("/", "/aws", "/aws/", "/aws/my-infra", "/aws/my-infra/res", "/orca", "/loom", "/loom/graph", "/azure", "/gcp", "/requirements", "/requirements/docker-compose", "/help", "/help/aws"):
            code, body = self.get(p)
            self.assertEqual(code, 200, p)
            self.assertIn(self.app.token, body, p)
            self.assertNotIn("__ORCA_TOKEN__", body, p)

    def test_other_paths_are_404(self):
        for p in ("/nope", "/aws/../etc/passwd", "/aws/.hidden", "/loom/a/b/c/d", "/orcax", "/api", "/aws//x", "/requirements/a/b/c/d"):
            self.assertEqual(self.get(p)[0], 404, p)

    def test_help_screenshots_exist(self):
        static = Path(__file__).resolve().parent.parent / "static"
        names = [n for n in __import__("re").findall(r'^ "([a-z-]+)": \{', (static / "help-shots.js").read_text(encoding="utf-8"), 8)]
        self.assertEqual(len(names), 25)
        for n in names:
            self.assertTrue((static / "help" / (n + ".png")).is_file(), n)

    def test_static_still_served(self):
        self.assertEqual(self.get("/static/router.js")[0], 200)
        for f in ("requirements.js", "requirements.css"):
            self.assertEqual(self.get("/static/" + f)[0], 200, f)


if __name__ == "__main__":
    unittest.main()
