import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

CLI = pathlib.Path(__file__).with_name("control.py")


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.env = dict(
            os.environ,
            GOOSE_OWNER_STATE=str(self.root / "state"),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            HOME=str(self.root),
        )
        for var in ["GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"]:
            self.env.pop(var, None)
        self.bin = self.root / ".local/bin"
        self.bin.mkdir(parents=True)
        self.worker = self.bin / "codex"
        self.worker.write_text("""#!/bin/sh
if [ "$1" = login ]; then echo 'Logged in using ChatGPT'; exit 0; fi
cat >/dev/null
if [ -e fail ]; then exit 2; fi
echo fixture >result
""")
        self.worker.chmod(0o700)
        for name in ("a", "b", "c", "d"):
            folder = self.root / name
            folder.mkdir()
            for args in [
                ["init", "-q"],
                [
                    "-c",
                    "user.email=test@example.invalid",
                    "-c",
                    "user.name=Test",
                    "commit",
                    "--allow-empty",
                    "-qm",
                    "base",
                ],
            ]:
                subprocess.run(["git", *args], cwd=folder, env=self.env, check=True)

    def cli(self, *args, ok=True, text=None):
        result = subprocess.run(
            [sys.executable, str(CLI), *map(str, args)],
            env=self.env,
            capture_output=True,
            text=True,
            input=text,
            timeout=25,
            check=False,
        )
        self.assertEqual(
            result.returncode == 0, ok, (args, result.stdout, result.stderr)
        )
        return result.stdout

    def add(self, key, folder, *args):
        self.cli(
            "enqueue",
            key,
            "demo",
            "--batch",
            "example",
            "--cwd",
            self.root / folder,
            *args,
            text="Nonsecret objective " + key,
        )
        self.cli("declare", key, "unit", "--", "test", "-f", "result")

    def report(self):
        return json.loads(self.cli("report", "example"))

    def test_morning_queue(self):
        self.add("first", "a")
        self.add("later", "b", "--after", "first")
        text = self.cli("morning")
        self.assertIn("first PLANNING | ready", text)
        self.assertIn("later PLANNING | dependency not current", text)
        self.assertNotIn("Nonsecret objective", text)
        self.cli("defer", "first", "private decision")
        text = self.cli("morning")
        self.assertNotIn("first PLANNING | ready", text)
        self.assertNotIn("private decision", text)
        self.assertEqual(self.report()["tasks"]["first"]["attempts"], 0)

    def test_priority_and_dependency(self):
        self.add("low", "a", "--priority", "3")
        self.add("first", "a", "--priority", "1")
        self.add("later", "b", "--after", "first")
        self.assertEqual(self.report()["ready"], ["first"])
        self.cli("phase", "later", "IMPLEMENTING", ok=False)
        self.cli("take", "first")
        self.cli("take", "low", ok=False)
        self.cli("take", "later", ok=False)
        self.cli("phase", "first", "VERIFYING")
        self.cli("check", "first", "unit", "--", "test", "-f", "result", ok=False)
        self.cli("phase", "first", "DELIVERED", ok=False)
        (self.root / "a/result").touch()
        self.cli("check", "first", "unit", "--", "test", "-f", "result")
        self.cli("phase", "first", "DELIVERED")
        self.assertIn("later", self.report()["ready"])
        (self.root / "a/result").unlink()
        self.assertNotIn("later", self.report()["ready"])
        self.assertFalse(self.report()["tasks"]["first"]["current"])

    def test_parallel_dispatch_and_no_implicit_execution(self):
        # Both processes must enter before either can finish. No real model calls.
        self.worker.write_text("""#!/bin/sh
if [ "$1" = login ]; then echo 'Logged in using ChatGPT'; exit 0; fi
cat >/dev/null
touch started
for _ in $(seq 1 50); do
    if [ -f ../a/started ] && [ -f ../b/started ]; then touch result; exit 0; fi
    sleep .05
done
exit 2
""")
        for name in "abcd":
            self.add(name, name)
        self.assertEqual(len(self.report()["ready"]), 3)
        self.cli("dispatch", "example", "--execute", "a", "a", ok=False)
        self.cli("dispatch", "example", "--execute", "a", "b", "c", "d", ok=False)
        self.assertFalse((self.root / "a/result").exists())
        self.cli("dispatch", "example", "--execute", "a", "b")
        for name in "ab":
            self.assertTrue((self.root / name / "result").exists())
            self.assertEqual(self.report()["tasks"][name]["state"], "VERIFYING")
            self.cli("receipt", name, ok=False)
        self.assertFalse((self.root / "c/result").exists())
        self.assertNotIn("Nonsecret", str(self.report()))

    def test_failure_recovery_and_limits(self):
        (self.root / "a/fail").touch()
        self.add("broken", "a")
        self.add("next", "b", "--after", "broken")
        for _ in range(3):
            self.cli("dispatch", "example", "--execute", "broken", ok=False)
            self.assertEqual(self.report()["tasks"]["broken"]["state"], "BLOCKED")
            self.cli("resume", "broken", ok=False)
            self.assertEqual(self.report()["ready"], [])
            if _ < 2:
                self.cli("requeue", "broken")
        self.cli("requeue", "broken", ok=False)
        self.cli(
            "enqueue",
            "x",
            "demo",
            "--batch",
            "example",
            "--cwd",
            self.root / "a",
            "--after",
            "missing",
            ok=False,
            text="goal",
        )

    def test_interruption_and_missing_worktree(self):
        self.add("work", "a")
        self.cli("take", "work")
        self.assertEqual(self.report()["ready"], [])
        self.cli("requeue", "work")
        self.assertEqual(self.report()["ready"], ["work"])
        (self.root / "a").rename(self.root / "gone")
        self.assertEqual(self.report()["ready"], [])
        self.cli("take", "work", ok=False)

    def deliver(self, key):
        self.cli("take", key)
        (self.root / "a/result").touch()
        self.cli("phase", key, "VERIFYING")
        self.cli("check", key, "unit", "--", "test", "-f", "result")
        self.cli("phase", key, "DELIVERED")

    def test_sequential_revalidation_and_branch(self):
        self.add("one", "a")
        self.add("two", "a", "--after", "one")
        self.deliver("one")
        self.cli("requeue", "two")
        self.cli("take", "two")
        (self.root / "a/change").touch()
        self.cli("phase", "two", "VERIFYING")
        self.cli("check", "two", "unit", "--", "test", "-f", "result")
        self.cli("phase", "two", "DELIVERED")
        self.assertFalse(self.report()["complete"])
        self.cli("recheck", "one", "unit", "--", "true", ok=False)
        self.cli("recheck", "one", "unit", "--", "test", "-f", "result")
        self.assertTrue(self.report()["complete"])
        subprocess.run(
            ["git", "checkout", "-qb", "other"],
            cwd=self.root / "a",
            env=self.env,
            check=True,
        )
        receipt = json.loads(self.cli("receipt", "one", "--explain", ok=False))
        self.assertEqual(receipt["reason"], "branch_mismatch")
        self.assertEqual(receipt["evidence"]["unit"]["reason"], "branch_mismatch")
        self.assertFalse(self.report()["complete"])

    def test_abrupt_exit_stops_worker(self):
        import time

        self.worker.write_text("""#!/bin/sh
if [ "$1" = login ]; then echo 'Logged in using ChatGPT'; exit 0; fi
cat >/dev/null
touch started
sleep 3
touch orphan
""")
        self.add("slow", "a")
        proc = subprocess.Popen(
            [sys.executable, str(CLI), "dispatch", "example", "--execute", "slow"],
            env=self.env,
        )
        try:
            for _ in range(100):
                if (self.root / "a/started").exists():
                    break
                time.sleep(0.05)
            self.assertTrue((self.root / "a/started").exists())
            self.cli("requeue", "slow", ok=False)
        finally:
            proc.kill()
            proc.wait()
        time.sleep(3.2)
        self.assertFalse((self.root / "a/orphan").exists())
        self.cli("requeue", "slow")

    def test_denies_non_subscription_login_and_undeclared_work(self):
        self.cli(
            "enqueue",
            "x",
            "demo",
            "--batch",
            "example",
            "--cwd",
            self.root / "a",
            text="goal",
        )
        self.assertEqual(self.report()["ready"], [])
        self.cli("declare", "x", "unit", "--", "true")
        self.worker.write_text('#!/bin/sh\necho "API key"\n')
        self.cli("dispatch", "example", "--execute", "x", ok=False)
        self.assertEqual(self.report()["tasks"]["x"]["attempts"], 0)
        self.assertEqual(self.report()["ready"], ["x"])
