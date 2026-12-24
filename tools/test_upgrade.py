"""Temporary-HOME integration tests for the conservative profile upgrader."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPGRADE = ROOT / "tools/upgrade.py"
INSTALL = ROOT / "install.py"


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = (Path(self.temp.name) / "home").resolve()
        self.home.mkdir()
        self.source = (Path(self.temp.name) / "source").resolve()
        self.source.mkdir()
        for name in ["settings.json", "goose-owner", "insights.py"]:
            shutil.copyfile(ROOT / name, self.source / name)
        for name in ["bridge", "control", "workflows"]:
            shutil.copytree(
                ROOT / name,
                self.source / name,
                symlinks=True,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        self.env = {
            "HOME": str(self.home),
            "PATH": "/usr/bin:/bin",
            "GOOSE_OWNER_BIN": "/bin/true",
        }
        self.base = self.home / ".local/share/goose-owner"
        subprocess.run(
            [sys.executable, str(INSTALL)],
            env=self.env,
            check=True,
            capture_output=True,
        )
        old_file = self.source / "control/control.py"
        old_file.write_bytes(old_file.read_bytes() + b"\n# fixture previous release\n")
        (self.base / "control/control.py").write_bytes(old_file.read_bytes())
        self.config = self.base / "profile/config/config.yaml"
        self.config_before = self.config.read_bytes()
        self.state = self.home / ".local/state/goose-owner"
        self.state.mkdir(parents=True)
        (self.state / "private").write_bytes(b"credential-like-state\0")

    def tearDown(self):
        self.temp.cleanup()

    def run_upgrade(self, *args, check=True):
        result = subprocess.run(
            [sys.executable, str(UPGRADE), "--from", str(self.source), *args],
            env=self.env,
            check=False,
            capture_output=True,
            text=True,
        )
        if check and result.returncode:
            self.fail(result.stderr)
        return result

    def test_dry_run_apply_and_rollback_preserve_profile_and_private_data(self):
        original = (self.base / "control/control.py").read_bytes()
        dry = self.run_upgrade()
        self.assertIn("Dry run", dry.stdout)
        self.assertEqual((self.base / "control/control.py").read_bytes(), original)
        self.run_upgrade("--apply")
        self.assertNotEqual((self.base / "control/control.py").read_bytes(), original)
        self.run_upgrade("--rollback", "--apply")
        self.assertEqual((self.base / "control/control.py").read_bytes(), original)
        self.assertEqual(self.config.read_bytes(), self.config_before)
        self.assertEqual(
            (self.state / "private").read_bytes(), b"credential-like-state\0"
        )

    def test_drift_refused_without_changes(self):
        target = self.base / "control/control.py"
        target.write_bytes(target.read_bytes() + b"user edit")
        result = self.run_upgrade(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("drift", result.stderr)
        self.assertTrue(target.read_bytes().endswith(b"user edit"))

    def test_symlinked_managed_file_refused(self):
        target = self.base / "control/control.py"
        saved = self.base / "control/control.saved"
        target.rename(saved)
        target.symlink_to(saved.name)
        result = self.run_upgrade(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("regular file", result.stderr)

    def test_wrong_public_launcher_symlink_refused(self):
        link = self.home / ".local/bin/goose-owner-task"
        link.unlink()
        link.symlink_to(self.base / "goose-owner")
        result = self.run_upgrade(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected symlink", result.stderr)

    def test_can_upgrade_again_after_rollback(self):
        self.run_upgrade("--apply")
        self.run_upgrade("--rollback", "--apply")
        self.run_upgrade("--apply")
        self.assertEqual(
            (self.base / "control/control.py").stat().st_mode & 0o777, 0o700
        )

    def test_reject_backup_link(self):
        outside = self.home / "outside"
        outside.mkdir()
        (self.base / ".upgrade-backups").symlink_to(outside)
        self.assertNotEqual(self.run_upgrade("--apply", check=False).returncode, 0)
        self.assertEqual(list(outside.iterdir()), [])

    def test_block_schedule_and_lock(self):
        for path in [
            self.home / "Library/LaunchAgents/local.goose-owner.night-run.plist",
            self.base / ".upgrade.lock",
        ]:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
            self.assertNotEqual(self.run_upgrade("--apply", check=False).returncode, 0)
            path.unlink()

    def test_pending_plan_and_settings_change(self):
        plan = self.state / "night.json"
        plan.write_text('{"status":"pending"}')
        self.assertNotEqual(self.run_upgrade("--apply", check=False).returncode, 0)
        plan.unlink()
        (self.source / "settings.json").write_text("{}")
        self.assertNotEqual(self.run_upgrade("--apply", check=False).returncode, 0)

    def test_symlinked_directory(self):
        directory = self.base / "control"
        directory.rename(self.home / "redirected")
        directory.symlink_to(self.home / "redirected")
        self.assertNotEqual(self.run_upgrade("--apply", check=False).returncode, 0)

    def test_second_write_failure_restores_first_file_and_mode(self):
        launcher = self.base / "goose-owner"
        old = launcher.read_bytes() + b"\n# old launcher\n"
        launcher.write_bytes(old)
        (self.source / "goose-owner").write_bytes(old)
        script = """
import sys
import upgrade
real=upgrade.os.replace
count=0
def injected(src,dst):
    global count
    count+=1
    if count==2: raise OSError('injected failure')
    real(src,dst)
upgrade.os.replace=injected
upgrade.main()
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, "--from", str(self.source), "--apply"],
            cwd=UPGRADE.parent,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn("injected failure", result.stderr)
        self.assertEqual(launcher.read_bytes(), old)
        self.assertEqual(launcher.stat().st_mode & 0o777, 0o700)
        self.run_upgrade("--apply")
