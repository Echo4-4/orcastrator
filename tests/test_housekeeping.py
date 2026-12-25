"""Version, changelog, .gitignore and CI workflow stay in step. Run:  python3 -m unittest discover -s tests -v"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orca import __version__  # noqa: E402


class Housekeeping(unittest.TestCase):
    def test_version_is_semver_and_in_the_changelog(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")
        self.assertIn(f"## {__version__}", (ROOT / "CHANGELOG.md").read_text())

    def test_version_flag(self):
        out = subprocess.run([sys.executable, str(ROOT / "orcastrator.py"), "--version"], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), f"Orcastrator {__version__}")

    def test_gitignore_keeps_caches_and_secrets_out(self):
        rules = (ROOT / ".gitignore").read_text().split()
        for r in ("__pycache__/", "*.py[cod]", "*.tfstate", "*.pem", ".env", ".terraform/"):
            self.assertIn(r, rules)

    def test_no_cache_files_tracked(self):
        if not (ROOT / ".git").exists():
            self.skipTest("not a git checkout")
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
        self.assertEqual([f for f in files if "__pycache__" in f or f.endswith(".pyc")], [])

    def test_ci_runs_both_suites_on_push_and_pull_request(self):
        wf = (ROOT / ".github" / "workflows" / "tests.yml").read_text()
        self.assertRegex(wf, r"(?m)^on:\s*\n\s+push:\s*\n\s+pull_request:")
        self.assertIn("unittest discover -s tests", wf)
        self.assertRegex(wf, r"working-directory: orca_panel[\s\S]*pytest -q tests")
        self.assertNotIn("secrets.", wf)            # the test workflow needs no secrets
        self.assertTrue(re.search(r"permissions:\s*\n\s+contents: read", wf))


if __name__ == "__main__":
    unittest.main()
