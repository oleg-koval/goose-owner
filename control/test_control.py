import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("control.py")


class ControlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.state = self.root / "state"
        self.run_git("init", "-q")
        self.run_git("config", "user.email", "test@example.invalid")
        self.run_git("config", "user.name", "Test")
        (self.repo / "tracked").write_text("base")
        self.run_git("add", ".")
        self.run_git("commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def run_git(self, *args):
        subprocess.run(
            ["git", "-C", str(self.repo), *args], check=True, capture_output=True
        )

    def cli(self, *args, stdin=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *map(str, args)],
            env={**os.environ, "GOOSE_OWNER_STATE": str(self.state)},
            capture_output=True,
            text=True,
            check=False,
            input=stdin,
        )

    def test_recall_trailing_space(self):
        self.repo = self.repo.rename(self.root / "repo ")
        admitted = self.cli("admit", "t", "p", "--cwd", self.repo)
        self.assertEqual(admitted.returncode, 0)
        self.assertEqual(self.cli("recall", "t").returncode, 0)
        recalled = self.cli("recall", "--cwd", self.repo)
        self.assertEqual(recalled.returncode, 0)
        self.assertEqual(json.loads(recalled.stdout)["task"], "t")

    def test_private_files(self):
        self.verifying()
        (self.repo / "secret.txt").write_text("a")
        self.assertEqual(self.cli("check", "t", "unit", "--", "true").returncode, 0)
        (self.repo / "secret.txt").write_text("b")
        for args in [("status", "t"), ("receipt", "t", "--explain")]:
            self.assertNotIn("secret.txt", self.cli(*args).stdout)
        output = self.cli("receipt", "t", "--files")
        self.assertEqual(output.returncode, 1)
        item = json.loads(output.stdout)["evidence"]["unit"]["files"]["items"][0]
        self.assertEqual(item, {"path": "secret.txt", "status": "M", "scope": "all"})

    def test_receipt_identity_and_explanation(self):
        self.verifying()
        self.assertEqual(self.cli("check", "t", "unit", "--", "true").returncode, 0)
        self.cli("phase", "t", "DELIVERED")
        db = self.state / "tasks.json"
        original = db.read_bytes()
        compact = json.loads(self.cli("receipt", "t").stdout)
        self.assertEqual(set(compact), {"task", "state", "checks", "current"})
        result = self.cli("receipt", "t", "--verbose")
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads(result.stdout)["evidence"]["unit"]
        tree = subprocess.check_output(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD^{tree}"], text=True
        ).strip()
        self.assertEqual(evidence["recorded"]["head_tree"], tree)
        self.assertEqual(evidence["recorded"], evidence["live"])
        (self.repo / "tracked").write_text("private-change")
        result = self.cli("receipt", "t", "--explain")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("private-change", result.stdout)
        self.assertNotIn(str(self.repo), result.stdout)
        e = json.loads(result.stdout)["evidence"]["unit"]
        self.assertEqual(e["changed"], ["tracked"])
        self.assertEqual(e["recorded"]["head_tree"], e["live"]["head_tree"])
        self.assertNotEqual(e["recorded"]["fingerprint"], e["live"]["fingerprint"])
        self.run_git("add", "tracked")
        (self.repo / "new").write_text("another change")
        e = json.loads(self.cli("receipt", "t", "--explain").stdout)["evidence"]["unit"]
        self.assertEqual(e["changed"], ["tracked", "index", "untracked"])
        self.assertEqual(original, db.read_bytes())
        self.repo.rename(self.root / "gone")
        e = json.loads(self.cli("receipt", "t", "--explain").stdout)["evidence"]["unit"]
        self.assertEqual(e["reason"], "checkout_unavailable")
        self.assertIsNone(e["live"])

    def test_legacy_and_not_run(self):
        self.verifying()
        e = json.loads(self.cli("receipt", "t", "--explain").stdout)["evidence"]["unit"]
        self.assertEqual(e["reason"], "not_run")
        self.cli("check", "t", "unit", "--", "true")
        self.cli("phase", "t", "DELIVERED")
        db = self.state / "tasks.json"
        data = json.loads(db.read_text())
        data["tasks"]["t"]["checks"]["unit"].pop("identity")
        db.write_text(json.dumps(data))
        self.assertEqual(self.cli("receipt", "t", "--verbose").returncode, 0)
        (self.repo / "extra").write_text("x")
        e = json.loads(self.cli("receipt", "t", "--explain").stdout)["evidence"]["unit"]
        self.assertIsNone(e["changed"])
        self.assertEqual(e["reason"], "fingerprint_changed")

    def test_checkpoint_recall_and_drift(self):
        self.verifying()
        self.cli("check", "t", "unit", "--", "true")
        note = {"goal": "repair", "done": "tests", "next": "inspect diff"}
        self.assertEqual(
            self.cli("checkpoint", "t", stdin=json.dumps(note)).returncode, 0
        )
        db = self.state / "tasks.json"
        before = db.read_bytes()
        child = self.repo / "sub"
        child.mkdir()
        result = json.loads(self.cli("recall", "--cwd", child).stdout)
        self.assertEqual(result["note"], note)
        self.assertEqual(result["tree"], "unchanged")
        self.assertTrue(result["checks"]["unit"])
        self.run_git("checkout", "-qb", "different")
        self.assertEqual(json.loads(self.cli("recall", "t").stdout)["tree"], "changed")
        (self.repo / "untracked").write_text("drift")
        self.assertFalse(json.loads(self.cli("recall", "t").stdout)["checks"]["unit"])
        self.assertEqual(before, db.read_bytes())
        self.repo.rename(self.root / "gone")
        self.assertEqual(json.loads(self.cli("recall", "t").stdout)["tree"], "missing")

    def test_recall_ambiguous_blocked_and_legacy(self):
        self.verifying()
        self.cli("phase", "t", "BLOCKED", "--reason", "waiting")
        self.cli("start", "second", "p", "--cwd", self.repo)
        result = self.cli("recall", "--cwd", self.repo)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(set(json.loads(result.stdout)["candidates"]), {"t", "second"})
        self.assertNotIn("waiting", result.stdout)
        view = json.loads(self.cli("recall", "t").stdout)
        self.assertEqual(view["state"], "BLOCKED")
        self.assertIsNone(view["note"])
        self.assertEqual(view["blocker"], "waiting")
        self.assertNotEqual(self.cli("recall", "--cwd", self.root).returncode, 0)
        self.assertEqual(json.loads(self.cli("status", "t").stdout)["state"], "BLOCKED")

    def test_checkpoint_validation_and_closed_tasks(self):
        self.verifying()
        for data in [
            "[]",
            "{}",
            "invalid",
            json.dumps({"goal": "x", "done": "d", "next": " " * 10}),
            json.dumps({"goal": "x", "done": "x", "next": "x" * 9000}),
        ]:
            self.assertNotEqual(self.cli("checkpoint", "t", stdin=data).returncode, 0)
        note = json.dumps({"goal": "g", "done": "private note", "next": "n"})
        self.assertEqual(self.cli("checkpoint", "t", stdin=note).returncode, 0)
        self.assertNotIn("private note", self.cli("morning").stdout)
        self.assertEqual(self.cli("forget", "t").returncode, 0)
        self.assertIsNone(json.loads(self.cli("recall", "t").stdout)["note"])
        self.cli("check", "t", "unit", "--", "true")
        self.cli("phase", "t", "DELIVERED")
        self.assertNotEqual(self.cli("recall", "--cwd", self.repo).returncode, 0)
        self.assertNotEqual(self.cli("checkpoint", "t", stdin=note).returncode, 0)
        self.assertEqual(self.cli("receipt", "t").returncode, 0)

    def verifying(self, argv=("true",)):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        self.cli("phase", "t", "PLANNING")
        self.cli("phase", "t", "IMPLEMENTING")
        self.cli("declare", "t", "unit", "--", *argv)
        self.cli("phase", "t", "VERIFYING")

    def test_morning_receipts_and_privacy(self):
        self.verifying()
        self.cli("check", "t", "unit", "--", "true")
        self.cli("phase", "t", "DELIVERED")
        self.cli("start", "other", "demo", "--cwd", self.repo)
        self.cli("defer", "other", "private question")
        self.cli("phase", "other", "BLOCKED", "--reason", "private blocker")
        db = self.state / "tasks.json"
        before = db.read_bytes()
        text = self.cli("morning").stdout
        self.assertIn("t DELIVERED | current", text)
        self.assertIn("delivered in last 24h", text)
        self.assertIn("other BLOCKED", text)
        self.assertIn("questions: 1", text)
        self.assertNotIn("private", text)
        self.assertNotIn(str(self.repo), text)
        (self.repo / "tracked").write_text("drift")
        self.assertIn("t DELIVERED | stale", self.cli("morning").stdout)
        self.repo.rename(self.root / "gone")
        self.assertIn("t DELIVERED | unavailable", self.cli("morning").stdout)
        self.assertEqual(before, db.read_bytes())

    def test_start_and_current_receipt(self):
        start = ("start", "test-1", "demo", "--cwd", self.repo)
        self.assertEqual(self.cli(*start).returncode, 0)
        self.assertNotEqual(self.cli(*start).returncode, 0)
        self.assertEqual(
            json.loads(self.cli("status", "test-1").stdout)["state"], "PLANNING"
        )
        self.assertNotEqual(self.cli("receipt", "test-1").returncode, 0)
        for args in [
            ("declare", "test-1", "unit", "--", "true"),
            ("phase", "test-1", "IMPLEMENTING"),
            ("phase", "test-1", "VERIFYING"),
            ("check", "test-1", "unit", "--", "true"),
        ]:
            self.assertEqual(self.cli(*args).returncode, 0)
        self.assertNotEqual(self.cli("receipt", "test-1").returncode, 0)
        self.assertEqual(self.cli("phase", "test-1", "DELIVERED").returncode, 0)
        result = self.cli("receipt", "test-1")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["current"], True)
        self.assertNotIn(str(self.repo), result.stdout)
        (self.repo / "tracked").write_text("drift")
        self.assertNotEqual(self.cli("receipt", "test-1").returncode, 0)

    def test_explicit_checks_and_current_tree_delivery(self):
        self.assertEqual(self.cli("admit", "t", "p", "--cwd", self.repo).returncode, 0)
        self.cli("phase", "t", "PLANNING")
        self.cli("phase", "t", "IMPLEMENTING")
        self.assertEqual(self.cli("declare", "t", "unit", "--", "true").returncode, 0)
        self.assertEqual(self.cli("phase", "t", "VERIFYING").returncode, 0)
        self.assertEqual(self.cli("check", "t", "unit", "--", "true").returncode, 0)
        (self.repo / "tracked").write_text("changed")
        self.assertNotEqual(self.cli("phase", "t", "DELIVERED").returncode, 0)

    def test_newline_untracked_and_symlink_are_fingerprinted_without_target_read(self):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        (self.repo / "line\nbreak").write_text("one")
        self.cli("phase", "t", "PLANNING")
        self.cli("phase", "t", "IMPLEMENTING")
        self.cli("declare", "t", "x", "--", "true")
        self.cli("phase", "t", "VERIFYING")
        self.cli("check", "t", "x", "--", "true")
        state = json.loads((self.state / "tasks.json").read_text())
        self.assertTrue(state["tasks"]["t"]["checks"]["x"]["ok"])
        (self.repo / "link").symlink_to(self.root / "absent")
        self.assertEqual(self.cli("status", "t").returncode, 0)

    def test_duplicate_admission_and_status_does_not_resume_or_mutate(self):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        self.assertNotEqual(
            self.cli("admit", "t", "other", "--cwd", self.repo).returncode, 0
        )
        self.cli("phase", "t", "BLOCKED", "--reason", "wait")
        before = (self.state / "tasks.json").read_bytes()
        self.cli("status", "t")
        self.assertEqual((self.state / "tasks.json").read_bytes(), before)
        state = json.loads((self.state / "tasks.json").read_text())
        self.assertEqual(state["tasks"]["t"]["state"], "BLOCKED")
        self.assertEqual((self.state.stat().st_mode & 0o777), 0o700)

    def test_resume_blocked_and_only_with_checkout(self):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        self.cli("phase", "t", "BLOCKED")
        import shutil

        shutil.rmtree(self.repo)
        self.assertNotEqual(self.cli("resume", "t").returncode, 0)
        self.repo.mkdir()
        self.run_git("init", "-q")
        self.assertEqual(self.cli("resume", "t").returncode, 0)
        state = json.loads((self.state / "tasks.json").read_text())
        self.assertEqual(state["tasks"]["t"]["state"], "IMPLEMENTING")

    def test_argv_digest_secret_and_failing_check_exit(self):
        secret = "CANARY_DO_NOT_STORE_789"
        self.verifying(("/bin/false", secret))
        raw = (self.state / "tasks.json").read_text()
        self.assertNotIn(secret, raw)
        self.assertNotIn("command", raw)
        self.assertIn("argv_digest", raw)
        self.assertNotEqual(
            self.cli("check", "t", "unit", "--", "/bin/true", secret).returncode, 0
        )
        result = self.cli("check", "t", "unit", "--", "/bin/false", secret)
        self.assertNotEqual(result.returncode, 0)
        state = json.loads((self.state / "tasks.json").read_text())
        self.assertFalse(state["tasks"]["t"]["checks"]["unit"]["ok"])

    def test_missing_program_and_timeout_fail(self):
        self.verifying(("program_that_does_not_exist_123",))
        self.assertNotEqual(
            self.cli(
                "check", "t", "unit", "--", "program_that_does_not_exist_123"
            ).returncode,
            0,
        )

    def test_timeout_fails_check(self):
        argv = (sys.executable, "-c", "import time; time.sleep(2)")
        self.verifying(argv)
        from unittest.mock import patch

        import control

        with (
            patch.object(control, "STATE", self.state),
            patch.object(control, "TIMEOUT", 0.01),
            patch.object(sys, "argv", [str(SCRIPT), "check", "t", "unit", "--", *argv]),
        ):
            self.assertEqual(control.main(), 1)

    def test_running_check_blocks_phase_change(self):
        self.verifying((sys.executable, "-c", "import time; time.sleep(1)"))
        process = subprocess.Popen(
            [
                sys.executable,
                str(SCRIPT),
                "check",
                "t",
                "unit",
                "--",
                sys.executable,
                "-c",
                "import time; time.sleep(1)",
            ],
            env={**os.environ, "GOOSE_OWNER_STATE": str(self.state)},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        import fcntl
        import time

        deadline = time.time() + 3
        while time.time() < deadline:
            matches = list(self.state.glob("task-*.lock"))
            if not matches:
                time.sleep(0.01)
                continue
            lockfile = matches[0]
            fd = os.open(lockfile, os.O_RDWR)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    break
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
            time.sleep(0.01)
        self.assertNotEqual(self.cli("phase", "t", "IMPLEMENTING").returncode, 0)
        process.communicate(timeout=4)
        self.assertEqual(process.returncode, 0)

    def test_check_requires_verifying_and_argv(self):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        self.cli("phase", "t", "PLANNING")
        self.cli("phase", "t", "IMPLEMENTING")
        self.cli("declare", "t", "x", "--", "true")
        self.assertNotEqual(self.cli("check", "t", "x", "--", "true").returncode, 0)
        self.cli("phase", "t", "VERIFYING")
        self.assertNotEqual(self.cli("check", "t", "x").returncode, 0)

    def test_failed_checks_persist_count_and_lock_out_fourth_run(self):
        self.verifying(("false",))
        for expected in (1, 2, 3):
            self.assertNotEqual(
                self.cli("check", "t", "unit", "--", "false").returncode, 0
            )
            state = json.loads((self.state / "tasks.json").read_text())
            self.assertEqual(
                state["tasks"]["t"]["checks"]["unit"]["attempts"], expected
            )
        history = state["tasks"]["t"]["checks"]["unit"]["history"]
        self.assertEqual([row[2] for row in history], [False, True, True])
        result = self.cli("check", "t", "unit", "--", "false")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("retry limit reached", result.stderr)
        (self.repo / "tracked").write_text("new tree")
        self.cli("check", "t", "unit", "--", "false")
        history = json.loads((self.state / "tasks.json").read_text())["tasks"]["t"][
            "checks"
        ]["unit"]["history"]
        self.assertEqual(len(history), 4)
        self.assertFalse(history[-1][2])

    def test_changed_tree_failure_is_counted(self):
        argv = (
            sys.executable,
            "-c",
            "from pathlib import Path; Path('tracked').write_text('changed')",
        )
        self.verifying(argv)
        self.assertNotEqual(self.cli("check", "t", "unit", "--", *argv).returncode, 0)
        state = json.loads((self.state / "tasks.json").read_text())
        self.assertEqual(state["tasks"]["t"]["checks"]["unit"]["attempts"], 1)

    def test_duplicate_declaration_rejects_different_argv(self):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        self.cli("phase", "t", "PLANNING")
        self.cli("phase", "t", "IMPLEMENTING")
        self.assertEqual(self.cli("declare", "t", "x", "--", "true").returncode, 0)
        self.assertNotEqual(self.cli("declare", "t", "x", "--", "false").returncode, 0)

    def test_symlink_target_is_fingerprinted(self):
        self.cli("admit", "t", "p", "--cwd", self.repo)
        (self.repo / "link").symlink_to("first")
        from control import fingerprint

        first = fingerprint(str(self.repo))[1]
        (self.repo / "link").unlink()
        (self.repo / "link").symlink_to("second")
        self.assertNotEqual(first, fingerprint(str(self.repo))[1])


if __name__ == "__main__":
    unittest.main()
