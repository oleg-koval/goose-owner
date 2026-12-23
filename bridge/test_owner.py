import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).parent
spec = importlib.util.spec_from_file_location("owner", ROOT / "owner.py")
owner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owner)


class Hooks(unittest.TestCase):
    def run_hook(self, name, payload, state, *args):
        env = dict(os.environ, GOOSE_OWNER_STATE=str(state))
        return subprocess.run(
            [sys.executable, str(ROOT / "owner.py"), name, *args],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )

    def test_metadata_only_and_private(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "state"
            state.mkdir(mode=0o755)
            self.run_hook(
                "lifecycle",
                {
                    "event": "PostToolUse",
                    "tool_name": "private tool",
                    "tool_input": {"command": "secret"},
                },
                state,
            )
            path = state / "lifecycle.jsonl"
            self.assertNotIn("secret", path.read_text())
            self.assertNotIn("private", path.read_text())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(state.stat().st_mode & 0o777, 0o755)
            self.assertEqual(
                json.loads(path.read_text()),
                {"event": "PostToolUse", "at": json.loads(path.read_text())["at"]},
            )

    def test_failure_fingerprint_and_category(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            payload = {
                "event": "PostToolUseFailure",
                "session_id": "secret-session",
                "tool_call_id": "private-id",
                "error": "timeout: secret",
                "tool_name": "shell",
            }
            for session in ["secret-session", "secret-session", "another"]:
                self.run_hook("lifecycle", dict(payload, session_id=session), state)
            text = (state / "lifecycle-failures.jsonl").read_text()
            self.assertNotIn("secret", text)
            self.assertNotIn("private", text)
            a, b, c = map(json.loads, text.splitlines())
            self.assertEqual(a["category"], "timeout")
            self.assertEqual(a["call"], b["call"])
            self.assertNotEqual(a["call"], c["call"])

    def test_real_guard_matcher_and_payload(self):
        for command in (
            "rm -fr /tmp/x",
            "rm -rf /tmp/x",
            "echo ok; sudo rm -rf /tmp/x",
            "  rm -Rf /tmp/x",
            "\n rm -r -f /tmp/x",
        ):
            self.assertTrue(owner.guard_match(command), command)
        for command in ("echo /tmp/rm -rf", "echo rm -rf in docs", "git status"):
            self.assertFalse(owner.guard_match(command), command)
        with tempfile.TemporaryDirectory() as d:
            result = self.run_hook(
                "guard",
                {"tool_name": "shell", "tool_input": {"command": "rm -fr /tmp/x"}},
                Path(d),
            )
            self.assertEqual(json.loads(result.stdout)["decision"], "block")

    def test_agterm_opt_in_valid_session_only(self):
        with (
            patch.dict(
                os.environ, {"AGTERM_ENABLED": "1", "AGTERM_SESSION_ID": "safe-1"}
            ),
            patch.object(owner.subprocess, "run") as run,
        ):
            owner.agterm("active")
            run.assert_called_once_with(
                [
                    "/opt/homebrew/bin/agtermctl",
                    "session",
                    "status",
                    "active",
                    "--target",
                    "safe-1",
                ],
                check=True,
                timeout=5,
                capture_output=True,
            )
        with (
            patch.dict(
                os.environ, {"AGTERM_ENABLED": "1", "AGTERM_SESSION_ID": "bad;target"}
            ),
            patch.object(owner.subprocess, "run") as run,
        ):
            owner.agterm("idle")
            run.assert_not_called()

    def test_hook_matchers_and_failure_briefing(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
        self.assertEqual(hooks["PreToolUse"][0]["matcher"], "^shell$")
        self.assertEqual(hooks["PostToolUse"][0]["matcher"], "^(shell|write|edit)$")
        self.assertEqual(
            hooks["PostToolUseFailure"][0]["matcher"], "^(shell|write|edit)$"
        )
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            self.run_hook(
                "lifecycle",
                {"event": "PostToolUseFailure", "error": "private failure"},
                state,
            )
            self.run_hook("lifecycle", {"event": "not-real", "error": "ignore"}, state)
            result = subprocess.run(
                [sys.executable, str(ROOT / "owner.py"), "briefing", "morning"],
                text=True,
                capture_output=True,
                env=dict(os.environ, GOOSE_OWNER_STATE=d),
                check=False,
            )
            self.assertEqual(result.returncode, 0)
            report = (state / "briefing-morning.txt").read_text()
            self.assertIn("Lifecycle failures recorded: 1", report)
            self.assertRegex(
                report.splitlines()[0],
                r"Morning briefing — \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}",
            )
            self.assertNotIn(
                "private failure", (state / "lifecycle-failures.jsonl").read_text()
            )
            (state / "briefing-morning.txt").write_text("x" * (64 * 1024))
            self.run_hook("lifecycle", {"event": "PostToolUseFailure"}, state)
            subprocess.run(
                [sys.executable, str(ROOT / "owner.py"), "briefing", "morning"],
                env=dict(os.environ, GOOSE_OWNER_STATE=d),
                check=True,
            )
            self.assertTrue((state / "briefing-morning.txt.1").exists())
            self.assertFalse((state / "briefing-morning.txt.2").exists())

    def test_briefing_write_failure_is_nonzero(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "file"
            state.write_text("blocks directory creation")
            result = subprocess.run(
                [sys.executable, str(ROOT / "owner.py"), "briefing", "morning"],
                env=dict(os.environ, GOOSE_OWNER_STATE=str(state)),
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)

    def test_morning_night_metadata(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(owner, "STATE", Path(d)),
            patch.object(owner.subprocess, "run") as run,
        ):
            run.side_effect = [
                subprocess.CompletedProcess([], 0, "summary"),
                subprocess.CompletedProcess(
                    [],
                    0,
                    json.dumps(
                        {
                            "status": "paused",
                            "folder": d,
                            "results": {"demo": "rate_limit"},
                            "goal": "secret",
                        }
                    ),
                ),
            ]
            self.assertEqual(owner.briefing("morning"), 0)
            report = (Path(d) / "briefing-morning.txt").read_text()
            self.assertIn("demo: rate_limit", report)
            self.assertIn("paused", report)
            self.assertIn(d, report)
            self.assertNotIn("secret", report)

    def test_launchd_jobs_are_explicit_and_distinct(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "state"
            state.mkdir(mode=0o750)
            env = dict(os.environ, GOOSE_OWNER_STATE=str(state))
            subprocess.run(
                [sys.executable, str(ROOT / "generate_launchd.py")],
                env=env,
                check=True,
                capture_output=True,
            )
            self.assertEqual(state.stat().st_mode & 0o777, 0o750)
            for name in ("morning", "overnight"):
                import plistlib

                job = plistlib.loads(
                    (state / f"local.goose-owner.{name}.plist").read_bytes()
                )
                self.assertEqual(job["ProgramArguments"][0], "/usr/bin/python3")
                self.assertEqual(job["ProgramArguments"][-1], name)
                self.assertEqual(
                    job["EnvironmentVariables"]["GOOSE_OWNER_STATE"], str(state)
                )

            job = plistlib.loads(
                (state / "local.goose-owner.night-run.plist").read_bytes()
            )
            self.assertEqual(
                job["ProgramArguments"],
                [
                    "/usr/bin/python3",
                    "-B",
                    str(Path.home() / ".local/share/goose-owner/control/control.py"),
                    "night",
                    "run",
                ],
            )
            self.assertFalse(job["RunAtLoad"])
            self.assertEqual(job["StartCalendarInterval"], {"Hour": 1, "Minute": 0})
            self.assertEqual(
                job["EnvironmentVariables"]["GOOSE_OWNER_STATE"], str(state)
            )


if __name__ == "__main__":
    unittest.main()
