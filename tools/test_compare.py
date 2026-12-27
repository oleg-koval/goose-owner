"""Branch comparisons in disposable repositories."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "git-receipt"


class BranchComparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_RECEIPT_STATE=str(self.home / "state"),
        )
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Example")
        self.git("config", "user.email", "demo@example.invalid")
        self.commit("initial", {"old": "before"})
        self.git("checkout", "-qb", "topic")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env)

    def commit(self, message, files):
        for name, value in files.items():
            (self.repo / name).write_text(value)
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def cli(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, str(CLI), *args],
            cwd=self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout

    def compare(self, expected=0):
        return json.loads(
            self.cli("compare", "--base", "main", "--json", expected=expected)
        )

    def test_equivalent_fix_with_unrelated_base_change(self):
        files = {f"private-{i}": "fix" for i in range(5)}
        self.commit("topic fix", files)
        self.cli("run", "unit", "--", "true")
        self.git("checkout", "-q", "main")
        self.commit("other PR", {**files, "unrelated": "new"})
        self.git("checkout", "-q", "topic")
        result = self.compare()
        self.assertEqual(result["changed_paths"], 5)
        self.assertEqual(result["differing_paths"], 0)
        self.assertNotIn("private-", json.dumps(result))
        self.assertIn("match", self.cli("compare", "--base", "main"))
        self.assertEqual(self.cli("show", "unit").strip(), "PASS")

    def test_partial_match_and_rename(self):
        self.git("mv", "old", "new")
        self.commit("move", {"line\nbreak": "one"})
        self.git("checkout", "-q", "main")
        self.commit("partial", {"line\nbreak": "one"})
        self.git("checkout", "-q", "topic")
        result = self.compare(1)
        self.assertEqual((result["changed_paths"], result["differing_paths"]), (3, 2))
        self.assertFalse((self.home / "state").exists())

    def test_dirty_never_reports_clean_match(self):
        self.assertEqual(self.compare()["changed_paths"], 0)
        for path in ("old", "untracked"):
            (self.repo / path).write_text("change")
            self.assertTrue(self.compare(1)["dirty"])
            self.git("add", path)
            self.assertTrue(self.compare(1)["dirty"])
            self.git("restore", "--staged", path)
            if path == "old":
                self.git("restore", path)
        self.assertIn("uncommitted", self.cli("compare", "--base", "main", expected=1))

    def test_invalid_or_unrelated_base(self):
        for name in ("missing", "main..HEAD", "--help", "HEAD~0"):
            self.cli("compare", "--base=" + name, expected=2)
        self.git("checkout", "--orphan", "separate", "-q")
        self.commit("other", {"other": "1"})
        self.cli("compare", "--base", "main", expected=2)

    def test_remote_and_ambiguous_names(self):
        self.git("update-ref", "refs/remotes/origin/main", "main")
        result = json.loads(self.cli("compare", "--base", "origin/main", "--json"))
        self.assertEqual(result["base_ref"], "refs/remotes/origin/main")
        self.git("branch", "origin/main")
        self.cli("compare", "--base", "origin/main", expected=2)
        self.cli("compare", "--base", "refs/remotes/origin/main")

    def test_base_changed_same_file_after_fix(self):
        self.commit("topic change", {"old": "fix"})
        self.git("checkout", "-q", "main")
        self.commit("other PR", {"old": "fix plus another edit"})
        self.git("checkout", "-q", "topic")
        self.assertEqual(self.compare(1)["differing_paths"], 1)

    def test_already_merged_with_newer_base(self):
        self.commit("topic change", {"old": "fix"})
        self.git("checkout", "-q", "main")
        self.git("merge", "--ff-only", "topic")
        self.commit("later", {"old": "newer version"})
        self.git("checkout", "-q", "topic")
        self.assertEqual(self.compare()["changed_paths"], 0)
        self.assertIn("No net committed changes", self.cli("compare", "--base", "main"))
