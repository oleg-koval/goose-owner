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

    def head(self):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"], text=True
        ).strip()

    def test_runtime_contract(self):
        flags = ["--runtime", "PYTHON", "--runtime", "IMAGE"]
        command = ["--", "true"]
        gate = ["gate", "unit", "--commit", self.head()]
        self.env.update(
            RECEIPT_RUNTIME_PYTHON="private-version", RECEIPT_RUNTIME_IMAGE="build42"
        )
        self.assertEqual(self.cli("run", "unit", *flags, *command).returncode, 0)
        state = next(self.state.rglob("*.json"))
        self.assertNotIn("private-version", state.read_text())
        self.env["UNRELATED_CACHE"] = "changed"
        self.assertEqual(
            self.cli(*gate, *flags[2:], *flags[:2], *command).returncode, 0
        )
        self.assertEqual(self.cli(*gate, *command).returncode, 1)
        self.assertEqual(self.cli("recheck", "unit", *command).returncode, 2)
        self.env["RECEIPT_RUNTIME_PYTHON"] = "updated"
        info = self.cli("show", "unit", "--explain")
        self.assertEqual(info.returncode, 1)
        self.assertEqual(json.loads(info.stdout)["reason"], "runtime_changed")
        self.assertNotIn("updated", info.stdout)
        self.assertEqual(self.cli(*gate, *flags, *command).returncode, 1)
        warning = self.cli("warn", "unit")
        self.assertEqual(warning.returncode, 0)
        self.assertIn("runtime_changed", warning.stdout)
        self.assertEqual(self.cli("recheck", "unit", *flags, *command).returncode, 0)
        self.assertEqual(self.cli(*gate, *flags, *command).returncode, 0)
        del self.env["RECEIPT_RUNTIME_IMAGE"]
        self.assertIn("runtime_missing", self.cli("show", "unit").stdout)
        self.assertEqual(self.cli(*gate, *flags, *command).returncode, 1)

    def test_blank_runtime_is_missing(self):
        marker = self.base / "probe"
        args = ["--runtime", "TOOL", "--", "touch", str(marker)]
        self.env["RECEIPT_RUNTIME_TOOL"] = "v1"
        self.assertEqual(self.cli("run", "unit", *args).returncode, 0)
        marker.unlink()
        for blank in ("", " \t"):
            self.env["RECEIPT_RUNTIME_TOOL"] = blank
            for action in ("run", "recheck"):
                self.assertEqual(self.cli(action, "unit", *args).returncode, 2)
                self.assertFalse(marker.exists())
            for action in ("show", "warn"):
                self.assertIn("runtime_missing", self.cli(action, "unit").stdout)
            gate = self.cli("gate", "unit", "--commit", self.head(), *args)
            self.assertEqual(gate.returncode, 1)

    def test_runtime_validation(self):
        marker = self.base / "side-effect"
        for flags in [
            ["--runtime", "PATH"],
            ["--runtime", "bad name"],
            ["--runtime", "A", "--runtime", "A"],
        ]:
            self.env["RECEIPT_RUNTIME_A"] = "v1"
            self.env.pop("RECEIPT_RUNTIME_PATH", None)
            self.assertEqual(
                self.cli("run", "unit", *flags, "--", "touch", str(marker)).returncode,
                2,
            )
            self.assertFalse(marker.exists())
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        self.assertEqual(
            self.cli(
                "gate", "unit", "--commit", self.head(), "--runtime", "A", "--", "true"
            ).returncode,
            1,
        )

    def test_gate_requires_exact_policy_and_never_executes(self):
        marker = self.base / "marker"
        cmd = [
            "--",
            sys.executable,
            "-c",
            f"from pathlib import Path; Path({str(marker)!r}).touch()",
        ]
        gate = ["gate", "unit", "--commit", self.head()]
        self.assertEqual(self.cli(*gate, *cmd).returncode, 1)
        self.assertFalse(marker.exists())
        self.assertEqual(self.cli("run", "unit", *cmd).returncode, 0)
        marker.unlink()
        self.assertEqual(self.cli(*gate, *cmd).returncode, 0)
        self.assertEqual(self.cli(*gate, "--", "true").returncode, 1)
        self.assertEqual(self.cli(*gate, "--scope", "tracked.txt", *cmd).returncode, 1)
        self.assertEqual(self.cli(*gate).returncode, 2)
        self.assertEqual(
            self.cli("gate", "unit", "--commit", "HEAD", *cmd).returncode, 2
        )
        self.assertFalse(marker.exists())

    def test_gate_requires_commit_evidence_and_consistent_tree(self):
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        gate = ["gate", "unit", "--commit", self.head(), "--", "true"]
        path = next(self.state.rglob("*.json"))
        data = json.loads(path.read_text())
        data["identity"].pop("commit")
        path.write_text(json.dumps(data))
        self.assertEqual(self.cli("show", "unit").returncode, 0)
        self.assertEqual(self.cli(*gate).returncode, 1)
        self.assertEqual(self.cli("recheck", "unit", "--", "true").returncode, 0)
        self.assertEqual(self.cli(*gate).returncode, 0)
        data = json.loads(path.read_text())
        data["identity"]["head_tree"] = "0" * 40
        path.write_text(json.dumps(data))
        self.assertNotEqual(self.cli(*gate).returncode, 0)

    def test_gate_scoped_edits_and_commit_binding(self):
        args = ["unit", "--scope", "tracked.txt", "--", "true"]

        def gate(commit):
            return self.cli("gate", "--commit", commit, *args)

        head = self.head()
        self.assertEqual(self.cli("run", *args).returncode, 0)
        (self.repo / "README.md").write_text("outside")
        self.assertEqual(gate(head).returncode, 0)
        self.assertEqual(
            self.cli("gate", "unit", "--commit", head, "--", "true").returncode, 1
        )
        (self.repo / "tracked.txt").write_text("changed")
        self.assertEqual(gate(head).returncode, 1)
        (self.repo / "tracked.txt").write_text("baseline\n")
        subprocess.run(
            [
                "git",
                "-C",
                str(self.repo),
                "commit",
                "--allow-empty",
                "-qm",
                "new candidate",
            ],
            check=True,
        )
        self.assertEqual(self.cli("show", "unit").returncode, 0)
        self.assertEqual(gate(head).returncode, 1)
        self.assertEqual(gate(self.head()).returncode, 1)

    def test_gate_dirty_baseline_and_warning(self):
        gate = ["gate", "unit", "--commit", self.head(), "--", "true"]
        self.assertEqual(self.cli("warn", "unit").returncode, 0)
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        (self.repo / "private.txt").write_text("not committed")
        warning = self.cli("warn", "unit")
        self.assertEqual(warning.returncode, 0)
        self.assertIn("WARNING", warning.stdout)
        self.assertNotIn("private.txt", warning.stdout)
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        self.assertEqual(self.cli(*gate).returncode, 1)
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        self.assertEqual(self.cli("show", "unit").returncode, 0)
        self.assertEqual(self.cli(*gate).returncode, 1)
        (self.repo / "private.txt").unlink()
        self.assertNotEqual(self.cli("run", "unit", "--", "false").returncode, 0)
        self.assertEqual(self.cli(*gate[:-1], "false").returncode, 1)
        next(self.state.rglob("*.json")).write_text("{}")
        self.assertEqual(self.cli(*gate).returncode, 2)
        self.assertEqual(self.cli("warn", "unit").returncode, 2)

    def test_files_scope_privacy_limit_and_baseline(self):
        odd = "hidden\nname"
        (self.repo / odd).write_text("before")
        self.assertEqual(
            self.cli("run", "unit", "--scope", "tracked.txt", "--", "true").returncode,
            0,
        )
        (self.repo / odd).write_text("after")
        for n in range(11):
            (self.repo / f"added{n}").write_text("x")
        out = self.cli("show", "unit", "--files")
        self.assertEqual(out.returncode, 0, out.stderr)
        files = json.loads(out.stdout)["files"]
        self.assertEqual((files["total"], len(files["items"])), (12, 10))
        self.assertNotIn("added0", self.cli("show", "unit", "--explain").stdout)
        (self.repo / "tracked.txt").unlink()
        out = self.cli("show", "unit", "--files", "--limit", "20")
        self.assertEqual(out.returncode, 1)
        rows = json.loads(out.stdout)["files"]["items"]
        self.assertEqual(
            rows[0], {"path": "tracked.txt", "status": "D", "scope": "inside"}
        )
        self.assertIn({"path": odd, "status": "M", "scope": "outside"}, rows)
        self.assertEqual(sum(r["status"] == "A" for r in rows), 11)
        self.assertEqual(
            self.cli("show", "unit", "--files", "--limit", "0").returncode, 2
        )

    def test_files_committed_rename_and_reversal(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True)

        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        git("mv", "tracked.txt", "moved.txt")
        git("commit", "-qm", "move")
        out = self.cli("show", "unit", "--files")
        self.assertEqual(out.returncode, 1)
        rows = json.loads(out.stdout)["files"]["items"]
        self.assertEqual(
            [(r["path"], r["status"]) for r in rows],
            [("moved.txt", "A"), ("tracked.txt", "D")],
        )
        git("revert", "--no-edit", "HEAD")
        out = self.cli("show", "unit", "--files")
        self.assertEqual(
            out.returncode, 1
        )  # different HEAD, even with no net file changes
        self.assertEqual(json.loads(out.stdout)["files"]["total"], 0)

    def test_files_dirty_index_commit_and_legacy(self):
        path = self.repo / "tracked.txt"
        path.write_text("dirty")
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)

        def rows():
            return json.loads(self.cli("show", "unit", "--files").stdout)["files"]

        self.assertEqual(rows()["total"], 0)
        path.write_text("new")
        self.assertEqual(rows()["items"][0]["status"], "M")

        def git(*args):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True)

        git("add", ".")
        path.write_text("dirty")
        self.assertEqual(rows()["total"], 1)
        git("commit", "-qm", "update")
        self.assertEqual(rows()["total"], 1)
        self.assertEqual(self.cli("recheck", "unit", "--", "true").returncode, 0)
        self.assertEqual(rows()["total"], 0)
        record = next(self.state.rglob("*.json"))
        data = json.loads(record.read_text())
        data.pop("file_state")
        record.write_text(json.dumps(data))
        self.assertIsNone(rows())

    def test_recheck_requires_matching_argv_and_invalidates_pass(self):
        marker = self.base / "counter"
        cmd = [
            sys.executable,
            "-c",
            f'from pathlib import Path; p=Path({str(marker)!r}); p.write_text("x" + (p.read_text() if p.exists() else "")); assert Path("tracked.txt").read_text().strip()=="baseline"',
        ]
        self.assertEqual(self.cli("recheck", "unit", "--", *cmd).returncode, 2)
        self.assertFalse(marker.exists())
        self.assertEqual(self.cli("run", "unit", "--", *cmd).returncode, 0)
        self.assertEqual(self.cli("recheck", "unit").returncode, 2)
        self.assertEqual(self.cli("recheck", "unit", "--", *cmd, "extra").returncode, 2)
        self.assertEqual(self.cli("show", "unit").returncode, 0)
        self.assertEqual(marker.read_text(), "x")
        self.assertNotIn(str(marker), next(self.state.rglob("*.json")).read_text())
        (self.repo / "tracked.txt").write_text("broken")
        self.assertEqual(self.cli("recheck", "unit", "--", *cmd).returncode, 1)
        (self.repo / "tracked.txt").write_text("baseline\n")
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        self.assertEqual(self.cli("recheck", "unit", "--", *cmd).returncode, 0)
        self.assertEqual(marker.read_text(), "xxx")

    def test_scope_inside_outside_and_recheck(self):
        folder = self.repo / "private dir"
        folder.mkdir()
        (folder / "a").write_text("x")

        def git(*args):
            subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True)

        git("add", ".")
        git("commit", "-qm", "add folder")
        args = ["unit", "--scope", "private dir/", "--", "true"]
        self.assertEqual(self.cli("run", *args).returncode, 0)
        self.assertEqual(self.cli("run", "strict", "--", "true").returncode, 0)
        (self.repo / "tracked.txt").write_text("outside")
        git("commit", "-qam", "outside")
        self.assertEqual(self.cli("show", "strict").returncode, 1)
        shown = self.cli("show", "unit", "--explain")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["scope_count"], 1)
        self.assertNotIn("private dir", shown.stdout)
        self.assertIn("scoped", self.cli("show", "unit").stdout)
        self.assertEqual(self.cli("recheck", "unit", "--", "true").returncode, 2)
        (folder / "b").write_text("new")
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        self.assertEqual(self.cli("recheck", *args).returncode, 0)
        git("add", ".")
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        self.assertEqual(self.cli("recheck", *args).returncode, 0)
        (folder / "a").write_text("inside")
        self.assertEqual(self.cli("show", "unit").returncode, 1)

        git("commit", "-qam", "inside")
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        self.assertEqual(self.cli("recheck", *args).returncode, 0)
        (folder / "a").write_text("second edit")
        git("commit", "-qam", "another inside change")
        detail = self.cli("show", "unit", "--explain")
        self.assertEqual(detail.returncode, 1)
        self.assertEqual(json.loads(detail.stdout)["changed"], ["head"])

    def test_recheck_legacy_unscoped_receipt(self):
        self.assertEqual(self.cli("run", "unit", "--", "true").returncode, 0)
        path = next(self.state.rglob("*.json"))
        record = json.loads(path.read_text())
        record.pop("scopes")
        path.write_text(json.dumps(record))
        self.assertEqual(self.cli("show", "unit").returncode, 0)
        self.assertEqual(self.cli("recheck", "unit", "--", "true").returncode, 0)

    def test_invalid_scopes_do_not_execute(self):
        marker = self.base / "marker"
        for path in (
            "",
            ".",
            "..",
            "/tmp",
            "missing",
            "*.txt",
            ":(exclude)tracked.txt",
            ".git",
            "a/../tracked.txt",
        ):
            with self.subTest(path=path):
                result = self.cli(
                    "run", "unit", "--scope", path, "--", "touch", str(marker)
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(marker.exists())

    def test_multiple_scopes_and_mutating_command(self):
        args = ["unit", "--scope", "tracked.txt", "--scope", "also", "--"]
        (self.repo / "also").write_text("y")
        subprocess.run(["git", "add", "also"], cwd=self.repo, env=self.env, check=True)
        self.assertEqual(self.cli("run", *args, "true").returncode, 0)
        (self.repo / "also").write_text("z")
        self.assertEqual(self.cli("show", "unit").returncode, 1)
        self.assertEqual(
            self.cli(
                "run", *args, sys.executable, "-c", "open('tracked.txt','w').close()"
            ).returncode,
            1,
        )
        self.assertEqual(self.cli("show", "unit").returncode, 1)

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
