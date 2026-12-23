import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "tasks.json"
        self.tasks = {
            k: {"state": "DELIVERED", "checks": {}, "blocker": "secret"}
            for k in ["a", "b"]
        }
        self.save()

    def save(self):
        self.db.write_text(json.dumps({"tasks": self.tasks}))

    def cli(self, *args, ok=True):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                Path(__file__).resolve().parents[1] / "insights.py",
                *args,
            ],
            capture_output=True,
            env={
                **os.environ,
                "HOME": str(self.root),
                "GOOSE_OWNER_STATE": str(self.root),
            },
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertNotIn("secret", result.stdout + result.stderr)
        return result.stdout.strip()

    def test_feedback_requires_distinct_evidence_and_preview(self):
        before = self.db.read_bytes()
        self.cli("--feedback", "missing", "concise", ok=False)
        self.cli("--feedback", "a", "run shell", ok=False)
        for _ in range(2):
            self.cli("--feedback", "a", "concise")
        self.cli("--preview", "concise", ok=False)
        self.cli("--feedback", "b", "concise")
        token = json.loads(self.cli("--preview", "concise"))["token"]
        self.cli("--activate", "concise", "bad", ok=False)
        self.assertNotIn("concise", self.cli("--active"))
        self.cli("--activate", "concise", token)
        self.assertIn("concise", self.cli("--active"))
        self.cli("--rollback")
        self.assertNotIn("concise", self.cli("--active"))
        self.cli("--activate", "concise", token, ok=False)
        self.cli("--forget", "concise")
        self.cli("--preview", "concise", ok=False)
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual((self.root / "learning.json").stat().st_mode & 0o777, 0o600)

    def test_metrics_and_privacy(self):
        now = int(time.time())
        for k, worker in [("a", "lead"), ("b", "codex")]:
            self.tasks[k]["queue"] = {"worker": worker, "attempts": 1}
            self.tasks[k]["checks"] = {
                "secret": {
                    "history": [
                        [now - 800000, "timeout", False],
                        [now, "nonzero_exit", False],
                        [now, "passed", True],
                    ]
                }
            }
        self.save()
        self.assertIn("lead: 1/1", self.cli("--learn"))
        out = self.cli("--learn")
        self.assertIn("codex: 1/1", out)
        self.assertIn("nonzero_exit: 2", out)
        self.assertIn("same-tree retries: 2", out)
        self.assertNotIn("timeout:", out)
        self.assertNotIn("secret", out)
        self.assertFalse((self.root / "learning.json").exists())

    def test_assignment_timing_and_exclusions(self):
        self.tasks["a"].update(
            queue={"worker": "lead", "attempts": 1, "assigned_at": 200},
            delivered_at=260,
        )
        self.tasks["b"].update(
            queue={"worker": "codex", "attempts": 2, "assigned_at": 200},
            delivered_at=300,
        )
        self.save()
        report = self.cli("--learn")
        self.assertIn("median 60s (n=1)", report)
        self.assertIn("codex: no sample", report)

    def test_second_rule_and_rollback(self):
        for rule in ["concise", "focused-checks"]:
            for k in ["a", "b"]:
                self.cli("--feedback", k, rule)
            view = json.loads(self.cli("--preview", rule))
            self.assertEqual(view["before"], self.cli("--active"))
            self.assertEqual(view["after"], self.cli("--activate", rule, view["token"]))
        self.assertEqual(self.cli("--rollback"), view["before"])
        self.cli("--rollback", ok=False)

    def test_corrupt_state_fails_closed(self):
        p = self.root / "learning.json"
        p.write_text('{"active":["secret"]}')
        self.cli("--active", ok=False)
        self.cli("--feedback", "a", "concise", ok=False)
        self.assertIn("secret", p.read_text())
