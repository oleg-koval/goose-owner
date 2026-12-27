"""Exercise the standalone CLI in a disposable repository, without Goose."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def demo(home):
    repo = home / "project"
    repo.mkdir()
    env = {
        "PATH": os.pathsep.join(
            [str(ROOT), str(Path(sys.executable).parent), "/usr/bin", "/bin"]
        ),
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_RECEIPT_STATE": str(home / "state"),
        "LC_ALL": "C",
    }

    def git(*args, expected=0):
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if result.returncode != expected:
            raise RuntimeError(
                result.stderr or result.stdout or "Unexpected Git exit code"
            )
        if args[0] == "receipt":
            print("$ git", *args)
            if result.stdout:
                print(result.stdout.strip())

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Demo")
    git("config", "user.email", "demo@example.invalid")
    (repo / "status.txt").write_text("draft\n")
    (repo / "README.md").write_text("Example\n")
    git("add", ".")
    git("commit", "-qm", "initial")
    git("checkout", "-qb", "topic")
    (repo / "status.txt").write_text("ready\n")
    git("commit", "-qam", "topic fix")
    check = ["--", "grep", "-qx", "ready", "status.txt"]
    git("receipt", "run", "unit", *check)
    git("receipt", "run", "status", "--scope", "status.txt", *check)
    print("# Edit README.md")
    (repo / "README.md").write_text("Updated\n")
    git("receipt", "show", "unit", expected=1)
    git("receipt", "show", "status")
    git("receipt", "recheck", "unit", *check)
    git("receipt", "show", "unit")
    print("# A different commit on main includes the fix and an unrelated edit.")
    git("restore", "README.md")
    git("checkout", "-q", "main")
    (repo / "status.txt").write_text("ready\n")
    (repo / "README.md").write_text("Other edit\n")
    git("commit", "-qam", "other PR")
    git("checkout", "-q", "topic")
    git("receipt", "compare", "--base", "main")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        demo(Path(tmp).resolve())
