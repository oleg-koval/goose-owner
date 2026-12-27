"""Black-box tests for the standalone git-receipt CLI (Python 3.9+)."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "git-receipt"


class StandaloneReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.state = self.base / "private-state"
        self.repo = self.base / "checkout"
        self.repo.mkdir()
        self.env = os.environ.copy()
        self.env["HOME"] = str(self.home)
        self.env["GIT_RECEIPT_STATE"] = str(self.state)
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(
            ["git", "-C", str(self.repo), "config", "user.name", "Receipt Test"],
            check=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                str(self.repo),
                "config",
                "user.email",
                "receipt@example.invalid",
            ],
            check=True,
        )
        (self.repo / "tracked.txt").write_text("baseline\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "tracked.txt"], check=True)
        subprocess.run(
            ["git", "-C", str(self.repo), "commit", "-qm", "baseline"], check=True
        )

    def tearDown(self):
        self.temp.cleanup()

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            cwd=str(self.repo),
            env=self.env,
            check=False,
            capture_output=True,
            text=True,
        )

    def test_stale_exit_and_restore(self):
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        (self.repo / "tracked.txt").write_text("private change")
        result = self.cli("show", "unit", "--explain")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("private change", result.stdout)
        self.assertEqual(json.loads(result.stdout)["changed"], ["tracked"])
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        (self.repo / "tracked.txt").write_text("baseline\n")
        self.assertEqual(self.cli("show", "unit").returncode, 0)

    def test_inconsistent_record_cannot_pass(self):
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        path = next(self.state.rglob("*.json"))
        data = json.loads(path.read_text())
        data["identity"]["fingerprint"] = "0" * 64
        path.write_text(json.dumps(data))
        self.assertEqual(self.cli("show", "unit").returncode, 2)

    def test_new_commit_changes_tree(self):
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        (self.repo / "tracked.txt").write_text("replacement")
        subprocess.run(
            ["git", "commit", "-qam", "edit"], cwd=self.repo, env=self.env, check=True
        )
        result = self.cli("show", "unit", "--verbose")
        self.assertEqual(result.returncode, 1)
        evidence = json.loads(result.stdout)
        self.assertEqual(evidence["changed"], ["head"])
        self.assertNotEqual(
            evidence["live"]["head_tree"], evidence["recorded"]["head_tree"]
        )

    def test_refuse_checkout_state(self):
        self.env["GIT_RECEIPT_STATE"] = str(self.repo / "bad")
        self.assertNotEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        self.assertFalse((self.repo / "bad").exists())

    def test_pass_and_show_do_not_rerun(self):
        marker = self.base / "runs"
        run = self.cli(
            "run",
            "unit",
            "--",
            sys.executable,
            "-c",
            f"from pathlib import Path; p=Path({str(marker)!r}); p.write_text(p.read_text()+'x' if p.exists() else 'x')",
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(marker.read_text(encoding="utf-8"), "x")
        shown = self.cli("show", "unit", "--explain")
        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        self.assertTrue(json.loads(shown.stdout)["current"])
        self.assertEqual(marker.read_text(encoding="utf-8"), "x")
        self.assertFalse(any(self.repo.rglob("__pycache__")))

    def test_failed_command_replaces_previous_pass(self):
        passed = self.cli("run", "build", "--", sys.executable, "-c", "pass")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        failed = self.cli(
            "run", "build", "--", sys.executable, "-c", "raise SystemExit(7)"
        )
        self.assertEqual(failed.returncode, 7)
        shown = self.cli("show", "build")
        self.assertNotEqual(shown.returncode, 0)
        self.assertIn("NOT PASS", shown.stdout)

    def test_worktree_change_during_command_invalidates_receipt(self):
        command = (
            "from pathlib import Path; Path('tracked.txt').write_text('changed\\n')"
        )
        result = self.cli("run", "mutating", "--", sys.executable, "-c", command)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("changed", result.stderr)
        shown = self.cli("show", "mutating")
        self.assertNotEqual(shown.returncode, 0)
        self.assertIn("NOT PASS", shown.stdout)

    def test_rejects_empty_command_and_unsafe_name(self):
        empty = self.cli("run", "empty", "--")
        self.assertNotEqual(empty.returncode, 0)
        unsafe = self.cli("run", "../escape", "--", sys.executable, "-c", "pass")
        self.assertNotEqual(unsafe.returncode, 0)

    def test_private_state_is_outside_checkout(self):
        result = self.cli("run", "private", "--", sys.executable, "-c", "pass")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.repo / ".git-receipt").exists())
        files = list(self.state.rglob("*.json"))
        self.assertEqual(len(files), 1)
        mode = files[0].stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()
