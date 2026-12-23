import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime
from unittest.mock import patch

import night
import test_queue

import control


class NightTests(unittest.TestCase):
    setUp = test_queue.QueueTests.setUp
    cli = test_queue.QueueTests.cli

    def prepare(self, name="a"):
        folder = self.root / name
        (folder / "test_demo.py").write_text(
            'import unittest\nfrom pathlib import Path\nclass Test(unittest.TestCase):\n def test_result(self): self.assertTrue(Path("result").is_file())\n'
        )
        for args in [
            ["add", "test_demo.py"],
            [
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "tests",
            ],
        ]:
            subprocess.run(["git", *args], cwd=folder, env=self.env, check=True)
        self.cli(
            "enqueue",
            name,
            "demo",
            "--batch",
            "example",
            "--cwd",
            folder,
            text="fixture goal",
        )
        self.cli(
            "declare", name, "unit", "--", "python3", "-B", "-m", "unittest", "discover"
        )

    def approve(self, *ids):
        view = json.loads(self.cli("night", "preview", *ids))
        self.cli("night", "approve", view["token"], *ids)
        return datetime.fromisoformat(view["date"] + "T01:02:00")

    def tick(self, dt):
        with (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(control, "STATE", self.root / "state"),
            patch.object(night, "clock", return_value=dt),
        ):
            night.tick()
        return json.loads(self.cli("night", "status"))

    def test_idle_approval_and_cancel(self):
        self.assertEqual(self.tick(datetime(2026, 1, 1, 1))["status"], "idle")
        self.prepare()
        self.cli("night", "approve", "wrong", "a", ok=False)
        dt = self.approve("a")
        self.assertEqual(self.tick(dt.replace(hour=0))["status"], "pending")
        self.cli("night", "cancel")
        self.assertEqual(self.tick(dt)["status"], "cancelled")

    def test_isolated_verify_and_consume_once(self):
        self.prepare()
        dt = self.approve("a")
        report = self.tick(dt)
        self.assertEqual(report["results"]["a"], "verified_for_review", report)
        self.assertFalse((self.root / "a/result").exists())
        self.assertEqual(self.tick(dt), report)
        self.assertNotIn("fixture goal", str(report))
        self.assertEqual(json.loads(self.cli("status", "a"))["state"], "BLOCKED")
        self.cli("receipt", "a", ok=False)

    def test_changed_goal_and_expiration(self):
        self.prepare()
        dt = self.approve("a")
        self.cli(
            "checkpoint",
            "a",
            text=json.dumps({"goal": "changed", "done": "a", "next": "b"}),
        )
        self.assertEqual(self.tick(dt)["results"]["a"], "stale")

    def test_expired(self):
        self.prepare()
        dt = self.approve("a")
        self.assertEqual(self.tick(dt.replace(hour=8))["status"], "expired")

    def test_rate_limit_stops_wave(self):
        self.prepare("a")
        self.prepare("b")
        self.worker.write_text(
            '#!/bin/sh\nif [ "$1" = login ]; then echo "Logged in using ChatGPT"; exit 0; fi\necho "rate limit exceeded" >&2\nexit 1\n'
        )
        dt = self.approve("a", "b")
        result = self.tick(dt)
        self.assertEqual(result["results"], {"a": "rate_limit", "b": "not_started"})
        self.assertEqual(self.tick(dt), result)

    def test_noop_worker_not_verified(self):
        self.prepare()
        self.worker.write_text('#!/bin/sh\necho "Logged in using ChatGPT"\n')
        result = self.tick(self.approve("a"))
        self.assertNotEqual(result["results"]["a"], "verified_for_review")

    def test_disallow_custom_command(self):
        self.prepare()
        self.cli("declare", "a", "other", "--", "sh", "-c", "true")
        self.cli("night", "preview", "a", ok=False)

    def test_rate_limit_detection(self):
        self.assertFalse(
            night.rate_limited(
                b'{"type":"item.completed","text":"document 429 rate limit exceeded"}'
            )
        )
        self.assertTrue(
            night.rate_limited(
                b'{"type":"turn.failed","error":{"code":"rate_limit_exceeded"}}'
            )
        )

    def test_contended_ledger_defers(self):
        self.prepare()
        dt = self.approve("a")
        with patch.object(control, "STATE", self.root / "state"):
            fd, _ = control.locked_data()
            try:
                self.assertEqual(self.tick(dt)["status"], "paused")
            finally:
                os.close(fd)
        self.assertEqual(json.loads(self.cli("status", "a"))["state"], "PLANNING")

    def test_failing_independent_check(self):
        self.prepare()
        self.worker.write_text(
            '#!/bin/sh\nif [ "$1" = login ]; then echo "Logged in using ChatGPT"; exit 0; fi\ncat >/dev/null\ntouch wrong_file\n'
        )
        self.assertEqual(
            self.tick(self.approve("a"))["results"]["a"], "tests_failed_or_empty"
        )

    def test_deadline(self):
        # The deadline includes supervisor startup; the child may never launch.
        command = ["/bin/sh", "-c", "sleep 1; touch orphan"]
        self.assertEqual(
            night.execute(command, self.root, self.env, 0.3, (), b"fixture"), "timeout"
        )
        time.sleep(1.3)
        self.assertFalse((self.root / "orphan").exists())

    def test_parent_loss(self):
        command = ["/bin/sh", "-c", "touch alive; sleep 1; touch orphan"]
        code = 'import night,os,sys; night.execute(sys.argv[2:],sys.argv[1],dict(os.environ),10,(),b"fixture")'
        with subprocess.Popen(
            [sys.executable, "-B", "-c", code, str(self.root), *command],
            cwd=test_queue.CLI.parent,
            env=self.env,
        ) as parent:
            try:
                for _ in range(100):
                    if (self.root / "alive").exists():
                        break
                    time.sleep(0.03)
                self.assertTrue((self.root / "alive").exists())
            finally:
                parent.kill()
        time.sleep(1.3)
        self.assertFalse((self.root / "orphan").exists())

    def test_incomplete_execution_not_replayed(self):
        self.prepare()
        dt = self.approve("a")
        p = self.root / "state/night.json"
        plan = json.loads(p.read_bytes())
        plan["status"] = "running"
        p.write_text(json.dumps(plan))
        self.assertEqual(
            json.loads(self.cli("night", "status"))["status"],
            "interrupted_review_required",
        )
        self.assertEqual(self.tick(dt)["status"], "interrupted_review_required")
        self.assertEqual(json.loads(self.cli("status", "a"))["state"], "PLANNING")
