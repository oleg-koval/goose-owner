"""Run the real controller against temporary Git fixtures, without installing Goose."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "control/control.py"


def demo(root, explain=False):
    env = {
        "HOME": str(root),
        "GOOSE_OWNER_STATE": str(root / "state"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LC_ALL": "C",
    }

    def run(repo, *args, expected=0, stdin=None, status=False):
        p = subprocess.run(
            args,
            cwd=repo,
            env=env,
            text=True,
            input=stdin,
            capture_output=True,
            check=False,
            timeout=20,
        )
        if p.returncode != expected:
            raise RuntimeError(p.stderr or p.stdout)
        if status:
            return p.stdout.rstrip(), p.returncode
        return p.stdout.rstrip()

    def task(repo, *args, **kwargs):
        return run(repo, sys.executable, "-B", CLI, *args, **kwargs)

    def project(name):
        repo = root / name
        repo.mkdir()
        run(repo, "git", "init", "-q")
        (repo / "status.txt").write_text("ready\n")
        run(repo, "git", "add", "status.txt")
        run(
            repo,
            "git",
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "commit",
            "-qm",
            "Initial fixture",
        )
        return repo

    snapshots = {}
    for key in ["search-api", "docs-links", "csv-export"]:
        repo = project(key)
        task(repo, "start", key, "demo", "--cwd", repo)
        check = ["unit", "--", "grep", "-qx", "ready", "status.txt"]
        task(repo, "declare", key, *check)
        task(repo, "phase", key, "IMPLEMENTING")
        task(repo, "phase", key, "VERIFYING")
        result = task(repo, "check", key, *check)
        task(repo, "phase", key, "DELIVERED")
        if key == "search-api":
            receipt = task(repo, "receipt", key)
            if json.loads(receipt)["current"] is not True:
                raise RuntimeError("Expected current evidence")
            snapshots["current"] = [
                (
                    "goose-owner-task check search-api unit -- grep -qx ready status.txt",
                    result,
                ),
                ("goose-owner-task phase search-api DELIVERED", ""),
                ("goose-owner-task receipt search-api", receipt),
            ]
            (repo / "status.txt").write_text("draft\n")
            stale, code = task(repo, "receipt", key, expected=1, status=True)
            if json.loads(stale)["current"] is not False:
                raise RuntimeError("Expected stale evidence")
            if explain:
                detail = json.loads(task(repo, "receipt", key, "--explain", expected=1))
                evidence = detail["evidence"]["unit"]
                if (
                    evidence["changed"] != ["tracked"]
                    or evidence["recorded"]["head_tree"]
                    != evidence["live"]["head_tree"]
                    or evidence["recorded"]["fingerprint"]
                    == evidence["live"]["fingerprint"]
                ):
                    raise RuntimeError("Expected one tracked edit at the same commit")
                return detail
            snapshots["stale"] = [
                ("echo draft > status.txt", ""),
                ("goose-owner-task receipt search-api", stale),
                ("echo $?", str(code)),
            ]
    repo = project("release")
    task(repo, "start", "release", "demo", "--cwd", repo)
    task(repo, "phase", "release", "BLOCKED", "--reason", "Waiting for approval")
    repo = project("parser")
    task(
        repo,
        "enqueue",
        "parser",
        "demo",
        "--batch",
        "cli",
        "--priority",
        "1",
        "--cwd",
        repo,
        stdin="Test the parser",
    )
    task(
        repo,
        "declare",
        "parser",
        "unit",
        "--",
        "python3",
        "-B",
        "-m",
        "unittest",
        "discover",
    )
    snapshots["morning"] = [("goose-owner-task morning", task(repo, "morning"))]
    return snapshots


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        output = demo(Path(tmp).resolve(), sys.argv[1:] == ["--explain"])
    if sys.argv[1:] in (["--json"], ["--explain"]):
        print(json.dumps(output))
    else:
        for pairs in output.values():
            for command, result in pairs:
                print("$ " + command)
                if result:
                    print(result)
