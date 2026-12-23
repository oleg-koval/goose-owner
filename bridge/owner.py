#!/usr/bin/env python3
"""Metadata-only Goose hooks and bounded local briefing helpers."""

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

STATE = Path(
    os.environ.get("GOOSE_OWNER_STATE", Path.home() / ".local/state/goose-owner")
)
LIMIT = 64 * 1024


def event():
    try:
        value = json.load(sys.stdin)
        return value if isinstance(value, dict) else {}
    except (ValueError, OSError):
        return {}


def private_dir():
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)


def append_private(path, line):
    private_dir()
    if path.exists() and path.stat().st_size >= LIMIT:
        rotated = path.with_suffix(path.suffix + ".1")
        if rotated.exists():
            rotated.unlink()
        os.replace(path, rotated)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(line[:LIMIT] + "\n")


def lifecycle():
    e = event()
    name = e.get("event")
    if name not in {
        "SessionStart",
        "SessionEnd",
        "PreToolUse",
        "PostToolUse",
        "PostToolUseFailure",
        "UserPromptSubmit",
        "Stop",
    }:
        return
    record = {"event": name, "at": datetime.now(timezone.utc).isoformat()}
    ids = (e.get("session_id"), e.get("tool_call_id"))
    if name in ("PostToolUse", "PostToolUseFailure") and all(
        isinstance(v, str) and v for v in ids
    ):
        record["call"] = hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:24]
        if e.get("tool_name") in ("shell", "write", "edit"):
            record["tool"] = e["tool_name"]
    if name == "PostToolUseFailure":
        error = str(e.get("error", ""))[:2048].lower()
        categories = (
            ("timeout", r"timeout|timed out"),
            ("permission", r"permission denied|not permitted"),
            ("missing", r"not found|no such file"),
            ("exit", r"exit code|exited with"),
        )
        record["category"] = next(
            (key for key, pattern in categories if re.search(pattern, error)), "other"
        )
    try:
        append_private(
            STATE
            / (
                "lifecycle-failures.jsonl"
                if name == "PostToolUseFailure"
                else "lifecycle.jsonl"
            ),
            json.dumps(record),
        )
    except OSError:
        pass


def guard_match(command):
    # Match command words only, so path names containing "rm -rf" are ignored.
    start = r"(?:^|[;&|\n])\s*(?:sudo\s+)?"
    return (
        bool(
            re.search(
                start
                + r"rm\s+-(?:[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*|[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*)\b",
                command,
                re.IGNORECASE,
            )
        )
        or bool(re.search(start + r"rm\s+-r\s+-f\b", command, re.IGNORECASE))
        or bool(
            re.search(
                start
                + r"(?:mkfs(?:\.|\s)|dd\s+if=|diskutil\s+erase|git\s+reset\s+--hard|git\s+clean\s+-[^\n]*f)",
                command,
                re.IGNORECASE,
            )
        )
    )


def guard():
    e = event()
    inp = e.get("tool_input") or {}
    command = inp.get("command", "") if isinstance(inp, dict) else ""
    print(
        json.dumps(
            {"decision": "block", "reason": "obvious destructive command pattern"}
            if guard_match(command)
            else {"decision": "allow"}
        )
    )


def agterm(status):
    session = os.environ.get("AGTERM_SESSION_ID", "")
    if (
        os.environ.get("AGTERM_ENABLED") != "1"
        or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", session)
        or status not in {"active", "idle", "blocked", "completed"}
    ):
        return
    try:
        subprocess.run(
            [
                "/opt/homebrew/bin/agtermctl",
                "session",
                "status",
                status,
                "--target",
                session,
            ],
            check=True,
            timeout=5,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def briefing(kind):
    out = [
        ("Overnight review" if kind == "overnight" else "Morning briefing")
        + f" — {datetime.now().astimezone().isoformat(timespec='seconds')}"
    ]
    try:
        p = subprocess.run(
            [str(Path.home() / ".local/bin/goose-owner-task"), "morning"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        out.append(
            "Engineering snapshot:\n"
            + (
                p.stdout[:12000]
                + (
                    "\n[Truncated; run goose-owner-task morning]"
                    if len(p.stdout) > 12000
                    else ""
                )
                if p.returncode == 0
                else "unavailable (command failed)."
            )
        )
    except (OSError, subprocess.TimeoutExpired):
        out.append("Task morning summary unavailable.")
    if kind == "morning":
        try:
            status = subprocess.run(
                [str(Path.home() / ".local/bin/goose-owner-task"), "night", "status"],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            plan = json.loads(status.stdout)
            lines = [f"Overnight {plan.get('date', '')}: {plan['status']}"]
            lines.extend(
                f"{key}: {result}" for key, result in plan.get("results", {}).items()
            )
            if plan.get("folder"):
                lines.append("Inspect candidates (not delivered): " + plan["folder"])
            out.append("\n".join(lines))
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ):
            out.append("Overnight status unavailable.")
    failures = STATE / "lifecycle-failures.jsonl"
    try:
        count = sum(1 for _ in failures.open()) if failures.exists() else 0
        out.append(f"Lifecycle failures recorded: {count}")
    except OSError:
        out.append("Lifecycle failure count unavailable.")
    try:
        append_private(STATE / f"briefing-{kind}.txt", "\n\n".join(out))
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "lifecycle":
        lifecycle()
    elif action == "guard":
        guard()
    elif action == "agterm":
        agterm(sys.argv[2])
    elif action == "briefing":
        sys.exit(briefing(sys.argv[2] if len(sys.argv) > 2 else "morning"))
