"""Foreground batch scheduling. Work is claimed atomically; model output is not evidence."""

import argparse
import concurrent.futures
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import control as ledger

LIMIT = 3
WORKER_TIMEOUT = 240


def slug(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value):
        raise argparse.ArgumentTypeError("use a short nonsecret slug")
    return value


def add_commands(parsers):
    p = parsers.add_parser("enqueue", help="read one nonsecret objective from stdin")
    p.add_argument("id", type=slug)
    p.add_argument("project", type=slug)
    p.add_argument("--batch", required=True, type=slug)
    p.add_argument("--priority", type=int, choices=(1, 2, 3), default=2)
    p.add_argument("--after", type=slug, action="append", default=[])
    p.add_argument("--cwd", required=True)
    for cmd in ("report", "dispatch"):
        p = parsers.add_parser(cmd)
        p.add_argument("batch", type=slug)
        if cmd == "dispatch":
            p.add_argument("--execute", nargs="+", required=True, type=slug)
    for cmd in ("take", "requeue"):
        parsers.add_parser(cmd).add_argument("id", type=slug)


def enqueue(x, data, goal, root, fp):
    tasks = data["tasks"]
    if x.id in tasks:
        raise ValueError("duplicate task ID")
    # Existing predecessors only: a cycle cannot be introduced.
    for dep in x.after:
        if ledger.task(data, dep).get("queue", {}).get("batch") != x.batch:
            raise ValueError("dependencies must belong to this batch")
    stamp = ledger.now()
    tasks[x.id] = {
        "project": x.project,
        "worktree": root,
        "state": "PLANNING",
        "created": stamp,
        "updated": stamp,
        "questions": [],
        "checks": {},
        "fingerprint": fp,
        "queue": {
            "batch": x.batch,
            "priority": x.priority,
            "after": list(dict.fromkeys(x.after)),
            "attempts": 0,
            "branch": ledger.branch(root),
        },
        "checkpoint": {
            "at": stamp,
            "branch": ledger.branch(root),
            "fingerprint": fp,
            "note": {
                "goal": goal,
                "done": "Queued",
                "next": "Plan checks and review scope",
            },
        },
    }
    ledger.save(data)
    print(x.id)


def snapshot(task):
    try:
        root, fp = ledger.fingerprint(task["worktree"])
        if root == task["worktree"] and task["queue"]["branch"] == ledger.branch(root):
            return fp
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def overlap(a, b):
    return os.path.commonpath([a, b]) in (a, b)


def report(data, batch):
    tasks = data["tasks"]
    group = {k: t for k, t in tasks.items() if t.get("queue", {}).get("batch") == batch}
    if not group:
        raise ValueError("unknown batch")
    busy = [
        t["worktree"]
        for t in tasks.values()
        if t["state"] in ("IMPLEMENTING", "VERIFYING")
    ]
    for tid, t in tasks.items():
        if t["state"] == "DELIVERED" and "queue" in t:
            try:
                os.close(ledger.task_lock(tid))
            except ValueError:
                busy.append(t["worktree"])
    capacity = max(
        0,
        LIMIT
        - sum(
            1
            for t in tasks.values()
            if "queue" in t and t["state"] in ("IMPLEMENTING", "VERIFYING")
        ),
    )
    rows = {}
    for key, t in group.items():
        q = t["queue"]
        fp = snapshot(t) if t["state"] in ("DELIVERED", "PLANNING") else None
        current = bool(
            t["state"] == "DELIVERED"
            and fp
            and t["checks"]
            and all(
                c.get("ok") and c.get("current") and c.get("fingerprint") == fp
                for c in t["checks"].values()
            )
        )
        row = {
            "state": t["state"],
            "priority": q["priority"],
            "after": q["after"],
            "attempts": q["attempts"],
            "worker": q.get("worker"),
            "current": current,
            "checks": len(t["checks"]),
            "questions": len(t["questions"]),
        }
        if t["state"] == "PLANNING":
            if not fp or fp != t["fingerprint"]:
                row["wait"] = "inspect worktree and requeue"
            elif not t["checks"]:
                row["wait"] = "declare checks"
            elif not t.get("checkpoint"):
                row["wait"] = "checkpoint required"
        rows[key] = row
    ready = []
    for key in sorted(group, key=lambda k: rows[k]["priority"]):
        row = rows[key]
        if row["state"] != "PLANNING" or "wait" in row:
            continue
        root = group[key]["worktree"]
        if not all(rows[d]["current"] for d in row["after"]):
            row["wait"] = "dependency not current"
        elif any(overlap(root, b) for b in busy):
            row["wait"] = "worktree reserved"
        elif len(ready) >= capacity:
            row["wait"] = "capacity"
        else:
            ready.append(key)
            busy.append(root)
    return {
        "batch": batch,
        "ready": ready,
        "tasks": rows,
        "complete": all(r["current"] for r in rows.values()),
    }


def requeue(t):
    q = t["queue"]
    if t["state"] == "DELIVERED" or q["attempts"] >= LIMIT:
        raise ValueError("closed or assignment limit reached")
    fp = snapshot(t)
    if not fp:
        raise ValueError("restore the recorded checkout and branch first")
    t.update(state="PLANNING", fingerprint=fp, updated=ledger.now())
    t.pop("blocker", None)
    q.pop("worker", None)
    for c in t["checks"].values():
        c.update(ok=False, current=False)


def worker_env():
    return {
        k: v
        for k, v in os.environ.items()
        if k in ("HOME", "USER", "PATH", "TMPDIR", "LANG", "LC_ALL")
    }


def codex():
    exe = Path.home() / ".local/bin/codex"
    auth = subprocess.run(
        [exe, "login", "status"],
        capture_output=True,
        timeout=10,
        check=False,
        env=worker_env(),
    )
    if auth.returncode or b"Logged in using ChatGPT" not in auth.stdout + auth.stderr:
        raise ValueError("ChatGPT login required; no API fallback")
    return exe


def supervise(parent):
    # This small supervisor inherits the task lock. It survives an abrupt
    # dispatcher exit long enough to terminate the worker process group.
    prompt = sys.stdin.buffer.read()
    if os.getppid() != parent:
        return 2
    args = [
        Path.home() / ".local/bin/codex",
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--sandbox",
        "workspace-write",
        "-",
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE, start_new_session=True) as proc:
        deadline = time.monotonic() + WORKER_TIMEOUT
        try:
            proc.stdin.write(prompt)
            proc.stdin.close()
            while proc.poll() is None:
                if os.getppid() != parent or time.monotonic() >= deadline:
                    return 124
                time.sleep(0.15)
            return int(proc.returncode != 0)
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()


def work(fd, t):
    prompt = (
        "One bounded local engineering assignment. Inspect rules and changes first. Work only in this trusted checkout. "
        "Preserve unrelated work. No commits, publication, credential access, external actions, delegation or task ledger writes. "
        "Implement the objective and run relevant local checks. The lead will independently verify. Objective:\n"
        + t["checkpoint"]["note"]["goal"]
    )
    if snapshot(t) != t["fingerprint"]:
        return "worktree changed before launch"
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), str(os.getpid())],
            env=worker_env(),
            cwd=t["worktree"],
            pass_fds=(fd,),
            start_new_session=True,
            input=prompt.encode(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode == 124:
            return "worker timeout"
        return "worker exited unsuccessfully" if result.returncode else None
    except OSError:
        return "worker launch error"


def run(x):
    locks = []
    if x.cmd == "enqueue":
        raw = sys.stdin.read(1201)
        if not raw.strip() or len(raw) > 1200:
            raise ValueError("supply a 1-1200 character nonsecret goal on stdin")
        root, fp = ledger.fingerprint(os.path.abspath(x.cwd))
    if x.cmd == "report":
        print(json.dumps(report(ledger.load(), x.batch)))
        return 0
    if x.cmd == "dispatch":
        if len(set(x.execute)) != len(x.execute) or len(x.execute) > LIMIT:
            raise ValueError("select up to three distinct ready IDs")
        codex()
    lock, data = ledger.locked_data()
    try:
        if x.cmd == "enqueue":
            enqueue(x, data, raw.strip(), root, fp)
            return 0
        if x.cmd in ("take", "requeue"):
            t = ledger.task(data, x.id)
            if "queue" not in t:
                raise ValueError("not a queued task")
            if x.cmd == "requeue":
                locks.append(ledger.task_lock(x.id))
                requeue(t)
                ledger.save(data)
                return 0
            batch = t["queue"]["batch"]
            selected = [x.id]
        else:
            batch = x.batch
            selected = x.execute
        ready = report(data, batch)["ready"]
        if not set(selected).issubset(ready):
            raise ValueError("not ready; inspect report before assignment")
        for key in selected:
            locks.append(ledger.task_lock(key))
            t = data["tasks"][key]
            t["queue"]["attempts"] += 1
            t["queue"]["worker"] = "lead" if x.cmd == "take" else "codex"
            t["queue"]["assigned_at"] = ledger.now()
            t.update(state="IMPLEMENTING", updated=ledger.now())
        ledger.save(data)
        if x.cmd == "take":
            return 0
        os.close(lock)
        lock = None
        # Keep task locks but not the ledger lock across the entire worker wave.
        with concurrent.futures.ThreadPoolExecutor(max_workers=LIMIT) as pool:
            jobs = {
                key: pool.submit(work, fd, data["tasks"][key])
                for key, fd in zip(selected, locks)
            }
            failures = {key: job.result() for key, job in jobs.items()}
        lock, data = ledger.locked_data()
        for key, reason in failures.items():
            t = data["tasks"][key]
            t.update(state="BLOCKED" if reason else "VERIFYING", updated=ledger.now())
            if reason:
                t["blocker"] = reason
        ledger.save(data)
        print(
            json.dumps(
                {key: reason or "review and verify" for key, reason in failures.items()}
            )
        )
        return int(any(failures.values()))
    finally:
        if lock is not None:
            os.close(lock)
        for fd in locks:
            os.close(fd)


if __name__ == "__main__":
    raise SystemExit(supervise(int(sys.argv[1])))
