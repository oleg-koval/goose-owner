#!/usr/bin/env python3
"""Small local task receipts for Goose owner workflows."""

import argparse
import fcntl
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

STATE = pathlib.Path(
    os.environ.get("GOOSE_OWNER_STATE", "~/.local/state/goose-owner")
).expanduser()
STATES = ["ADMITTED", "PLANNING", "IMPLEMENTING", "VERIFYING", "BLOCKED", "DELIVERED"]
TRANSITIONS = {
    "ADMITTED": {"PLANNING", "BLOCKED"},
    "PLANNING": {"IMPLEMENTING", "BLOCKED"},
    "IMPLEMENTING": {"VERIFYING", "BLOCKED"},
    "VERIFYING": {"IMPLEMENTING", "BLOCKED", "DELIVERED"},
    "BLOCKED": {"PLANNING", "IMPLEMENTING", "VERIFYING"},
    "DELIVERED": set(),
}
TIMEOUT = 300


def now():
    return int(time.time())


def db():
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    return STATE / "tasks.json"


def load():
    p = db()
    return json.loads(p.read_text()) if p.exists() else {"tasks": {}, "lessons": []}


def save(data):
    p = db()
    fd, tmp = tempfile.mkstemp(dir=STATE)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def git(root, *args):
    return subprocess.run(
        ["git", "-C", root, *args], capture_output=True, check=True, timeout=30
    ).stdout


def snapshot(root, scopes=()):
    root = os.fsdecode(git(root, "rev-parse", "--show-toplevel").removesuffix(b"\n"))
    commit, tree = git(root, "rev-parse", "HEAD", "HEAD^{tree}").decode().splitlines()
    # Keep the original aggregate encoding so existing Owner receipts remain readable.
    aggregate = hashlib.sha256((commit + "\n").encode())
    parts = {"head": commit}
    paths = ()
    if scopes:
        paths = ("--", *scopes)
        entries = git(
            root, "--literal-pathspecs", "ls-tree", "-r", "-z", commit, *paths
        )
        parts["head"] = hashlib.sha256(entries).hexdigest()
    for key, flags in [("tracked", ()), ("index", ("--cached",))]:
        diff = git(
            root,
            "--literal-pathspecs",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--binary",
            *flags,
            commit,
            *paths,
        )
        aggregate.update(diff)
        parts[key] = hashlib.sha256(diff).hexdigest()
    untracked = hashlib.sha256()
    names = git(
        root,
        "--literal-pathspecs",
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
        *paths,
    ).split(b"\0")
    for raw in filter(None, names):
        full = pathlib.Path(root) / os.fsdecode(raw)
        if full.is_symlink():
            value = os.fsencode(os.readlink(full))
        elif full.is_file():
            value = full.read_bytes()
        else:
            value = b""
        for digest in (aggregate, untracked):
            digest.update(raw + b"\0")
            digest.update(value)
    parts["untracked"] = untracked.hexdigest()
    if scopes:
        # Outside commits must not invalidate an explicitly limited receipt.
        aggregate = hashlib.sha256(
            json.dumps(["scope-v1", scopes, parts], sort_keys=True).encode()
        )
    return root, {
        "fingerprint": aggregate.hexdigest(),
        "head_tree": tree,
        "commit": commit,
        "parts": parts,
    }


def fingerprint(root):
    root, identity = snapshot(root)
    return root, identity["fingerprint"]


def file_options(parser):
    parser.add_argument(
        "--files",
        action="store_true",
        help="include private changed paths in JSON (default: ten per check)",
    )
    parser.add_argument("--limit", type=int, help="positive path limit for --files")


def file_limit(parser, args):
    if args.limit is not None and (not args.files or args.limit < 1):
        parser.error("--limit requires --files and a positive number")
    return (args.limit or 10) if args.files else None


def file_state(root, identity):
    # Git retains clean files in the tree. Store only dirty paths and metadata,
    # never their contents. Porcelain v2 includes staged object IDs and modes.
    if not identity:
        return None
    try:
        raw = git(
            root,
            "--no-optional-locks",
            "status",
            "--porcelain=v2",
            "-z",
            "--no-renames",
            "--untracked-files=all",
        )
        dirty = {}
        for entry in filter(None, raw.split(b"\0")):
            if entry.startswith(b"? "):
                meta, name = b"?", entry[2:]
                in_head, present, submodule = False, True, False
            elif entry.startswith(b"1 "):
                *fields, name = entry.split(b" ", 8)
                meta = b" ".join(fields)
                in_head = fields[3] != b"000000"
                present = fields[5] != b"000000"
                submodule = fields[2].startswith(b"S")
            else:
                return None  # unresolved merge or unsupported status
            path = os.fsdecode(name)
            if path in dirty:
                # A staged deletion may also be present as an untracked file.
                in_head = dirty[path][1]
                meta += dirty[path][2].encode()
            digest = hashlib.sha256(meta + b"\0")
            full = pathlib.Path(root) / path
            if present:
                if full.is_symlink():
                    digest.update(b"L" + os.fsencode(os.readlink(full)))
                elif full.is_file():
                    digest.update(b"F")
                    with full.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(131072), b""):
                            digest.update(chunk)
                elif submodule:
                    digest.update(b"S" + git(full, "rev-parse", "HEAD"))
                else:
                    return None
            dirty[path] = [present, in_head, digest.hexdigest()]
        if (
            git(root, "rev-parse", "HEAD^{tree}").decode().strip()
            != identity["head_tree"]
        ):
            return None
        return dirty
    except (OSError, subprocess.SubprocessError):
        return None


def changed_files(root, record, live, current, limit):
    old = record.get("file_state")
    if not isinstance(old, dict) or current is None or not record.get("identity"):
        return None
    if any(
        not isinstance(v, list)
        or len(v) != 3
        or type(v[0]) is not bool
        or type(v[1]) is not bool
        or not isinstance(v[2], str)
        for v in old.values()
    ):
        return None
    before = record["identity"].get("head_tree")
    after = live["head_tree"]
    committed = {}
    if before != after:
        if (
            not isinstance(before, str)
            or len(before) not in (40, 64)
            or any(c not in "0123456789abcdef" for c in before)
        ):
            return None
        try:
            delta = git(
                root,
                "diff-tree",
                "--no-commit-id",
                "--name-status",
                "-r",
                "-z",
                "--no-renames",
                "--no-ext-diff",
                before,
                after,
                "--",
            ).split(b"\0")
        except (OSError, subprocess.SubprocessError):
            return None
        committed = {os.fsdecode(p): s for s, p in zip(delta[::2], delta[1::2])}
    scopes = record.get("scopes", [])
    rows = []
    for path in old.keys() | current.keys() | committed.keys():
        if path not in committed and old.get(path) == current.get(path):
            continue
        change = committed.get(path)
        # For a clean side, infer presence from the tree delta or the other
        # side's HEAD mode when both commits have the same entry.
        if change:
            was, now = change != b"A", change != b"D"
        else:
            was = now = (old.get(path) or current[path])[1]
        if path in old:
            was = old[path][0]
        if path in current:
            now = current[path][0]
        status = "A" if now and not was else "D" if was and not now else "M"
        scope = "all"
        if scopes:
            scope = (
                "inside"
                if any(path == s or path.startswith(s + "/") for s in scopes)
                else "outside"
            )
        rows.append({"path": path, "status": status, "scope": scope})
    rows.sort(key=lambda r: (r["scope"] == "outside", r["path"]))
    return {"total": len(rows), "items": rows[:limit]}


def public_checks(t):
    return {
        n: {k: v for k, v in c.items() if k != "file_state"}
        for n, c in t["checks"].items()
    }


def explain_check(record, live, unavailable=None):
    recorded = record.get("identity") or None
    fp = record.get("fingerprint")
    changed = None
    if recorded and live:
        changed = [
            k
            for k in ("head", "tracked", "index", "untracked")
            if recorded["parts"][k] != live["parts"][k]
        ]
    if unavailable or not live:
        reason = unavailable or "checkout_unavailable"
    elif not record.get("ok") or not record.get("current"):
        reason = record.get("outcome") or "not_run"
        if reason == "passed":
            reason = "not_current"
    elif not fp:
        reason = "missing_evidence"
    elif fp != live["fingerprint"]:
        reason = "fingerprint_changed"
    else:
        reason = "current"

    def summary(identity):
        return (
            {key: identity[key] for key in ("fingerprint", "head_tree")}
            if identity
            else None
        )

    return {
        "algorithm": "sha256",
        "current": reason == "current",
        "recorded": summary(recorded)
        or ({"fingerprint": fp, "head_tree": None} if fp else None),
        "live": summary(live),
        "reason": reason,
        "changed": changed,
        "outcome": record.get("outcome"),
        "checked_at": record.get("time"),
    }


def inspect_receipt(t):
    try:
        root, identity = snapshot(t["worktree"])
        if root != t["worktree"]:
            return None, "worktree_mismatch"
        if "queue" in t and branch(root) != t["queue"]["branch"]:
            return identity, "branch_mismatch"
        return identity, None
    except (OSError, subprocess.SubprocessError):
        return None, "checkout_unavailable"


def task(data, tid):
    if tid not in data["tasks"]:
        raise ValueError("unknown task")
    return data["tasks"][tid]


def locked_data():
    lock = os.open(STATE / "lock", os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock, load()


def task_lock(tid):
    fd = os.open(
        STATE / ("task-" + hashlib.sha256(tid.encode()).hexdigest() + ".lock"),
        os.O_CREAT | os.O_RDWR,
        0o600,
    )
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise ValueError("task has an operation in progress")
    return fd


def argv_digest(argv):
    return hashlib.sha256(
        json.dumps(argv, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def read_note():
    raw = sys.stdin.read(8193)
    if len(raw) > 8192:
        raise ValueError("checkpoint too long")
    try:
        note = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("expected checkpoint JSON on stdin") from None
    if not isinstance(note, dict) or set(note) != {"goal", "done", "next"}:
        raise ValueError("expected goal, done and next only")
    if not all(
        isinstance(v, str) and v.strip() and len(v) <= 1200 for v in note.values()
    ):
        raise ValueError("each field needs 1-1200 characters")
    return note


def branch(root):
    return git(root, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()


def recall(data, tid, cwd):
    if tid is None:
        try:
            root = os.fsdecode(
                git(cwd, "rev-parse", "--show-toplevel").removesuffix(b"\n")
            )
        except (OSError, subprocess.SubprocessError):
            root = None
        matches = [
            i
            for i, t in data["tasks"].items()
            if root and t["worktree"] == root and t["state"] != "DELIVERED"
        ]
        if len(matches) != 1:
            print(
                json.dumps(
                    {
                        "candidates": sorted(matches),
                        "reason": "select an explicit task ID"
                        if matches
                        else "no open task in this worktree",
                    }
                )
            )
            return 1
        tid = matches[0]
    t = task(data, tid)
    saved = t.get("checkpoint", {})
    tree = "missing"
    fp = None
    current_branch = None
    try:
        root, actual = fingerprint(t["worktree"])
        if root == t["worktree"]:
            current_branch = branch(root)
            fp = actual
            tree = (
                "unchanged"
                if saved
                and saved["fingerprint"] == fp
                and saved["branch"] == current_branch
                else ("changed" if saved else "no_checkpoint")
            )
    except (OSError, subprocess.SubprocessError):
        pass
    checks = {
        n: bool(fp and c.get("fingerprint") == fp and c.get("ok") and c.get("current"))
        for n, c in t["checks"].items()
    }
    print(
        json.dumps(
            {
                "task": tid,
                "project": t["project"],
                "worktree": t["worktree"],
                "state": t["state"],
                "tree": tree,
                "branch": current_branch,
                "saved_branch": saved.get("branch"),
                "saved_at": saved.get("at"),
                "note": saved.get("note"),
                "checks": checks,
                "blocker": t.get("blocker"),
                "questions": t.get("questions", []),
            }
        )
    )
    return 0


def receipt_tree(t):
    identity, error = inspect_receipt(t)
    return None if error else identity["fingerprint"]


def morning(data):
    import owner_queue

    sections = {
        name: []
        for name in (
            "Needs review",
            "Ready for local review",
            "In progress / waiting",
            "Current receipts",
        )
    }
    batches = {}
    recent = 0
    for key, t in data["tasks"].items():
        state = t["state"]
        label = f"{json.dumps(key)[1:-1]} {state} | "
        questions = len(t.get("questions", []))
        section = "Needs review"
        if state == "DELIVERED":
            fp = receipt_tree(t)
            checks = t["checks"].values()
            passed = sum(
                bool(
                    fp
                    and c.get("ok")
                    and c.get("current")
                    and c.get("fingerprint") == fp
                )
                for c in checks
            )
            if checks and passed == len(checks):
                section = "Current receipts"
                detail = f"current ({passed}/{len(checks)} checks)"
                if "delivered_at" not in t:
                    detail += " | delivery date unknown"
                elif 0 <= now() - t["delivered_at"] < 86400:
                    recent += 1
                    detail += " | delivered in last 24h"
                else:
                    detail += time.strftime(
                        " | delivered %Y-%m-%d", time.localtime(t["delivered_at"])
                    )
            else:
                detail = (
                    "stale; inspect receipt and diff"
                    if fp
                    else "unavailable; inspect checkout and branch"
                )
        elif state == "BLOCKED" or questions:
            detail = "inspect blocker" if state == "BLOCKED" else "decision needed"
        elif state == "PLANNING" and "queue" in t:
            batch = t["queue"]["batch"]
            if batch not in batches:
                batches[batch] = owner_queue.report(data, batch)
            report = batches[batch]
            if key in report["ready"]:
                section = "Ready for local review"
                detail = f"ready in {batch} (P{t['queue']['priority']}); confirm scope before take"
            else:
                section = "In progress / waiting"
                detail = report["tasks"][key].get("wait", "inspect batch")
        else:
            section = "In progress / waiting"
            detail = (
                "inspect checks"
                if state == "VERIFYING"
                else "inspect status and checkpoint"
            )
        if questions:
            detail += f" | recorded questions: {questions}"
        sections[section].append(label + detail)
    print(
        f"{len(data['tasks'])} tasks | {len(sections['Needs review'])} need review | {recent} current deliveries dated within 24h"
    )
    for heading, rows in sections.items():
        if rows:
            print(f"\n{heading} ({len(rows)})")
            print(*rows, sep="\n")
    return 0


def main():
    import night
    import owner_queue

    p = argparse.ArgumentParser(prog="goose-owner-task")
    s = p.add_subparsers(dest="cmd", required=True)
    owner_queue.add_commands(s)
    night.commands(s)
    for name in ("admit", "start"):
        a = s.add_parser(name)
        a.add_argument("id")
        a.add_argument("project")
        a.add_argument("--cwd", default=".")
        a.add_argument("--question", action="append", default=[])
    q = s.add_parser("recall")
    q.add_argument("id", nargs="?")
    q.add_argument("--cwd", default=".")
    for name in ("resume", "status", "receipt", "checkpoint", "forget"):
        q = s.add_parser(name)
        q.add_argument("id")
        if name == "receipt":
            file_options(q)
            q.add_argument(
                "--explain",
                "--verbose",
                action="store_true",
                help="show per-check Git tree IDs, fingerprints and reasons",
            )
    q = s.add_parser("phase")
    q.add_argument("id")
    q.add_argument("state", choices=STATES)
    q.add_argument("--reason", default="")
    q = s.add_parser("defer")
    q.add_argument("id")
    q.add_argument("question")
    for name in ("declare", "check", "recheck"):
        q = s.add_parser(name)
        q.add_argument("id")
        q.add_argument("name")
        q.add_argument("argv", nargs=argparse.REMAINDER)
    s.add_parser("morning")
    q = s.add_parser("retro")
    q.add_argument("id")
    q.add_argument("--lesson", default="")
    q = s.add_parser("lessons")
    q.add_argument("project")
    x = p.parse_args()
    limit = file_limit(p, x) if x.cmd == "receipt" else None
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        if x.cmd == "night":
            return night.run(x)
        if x.cmd in ("enqueue", "take", "requeue", "dispatch", "report"):
            return owner_queue.run(x)
        if x.cmd == "morning":
            return morning(load())
        if x.cmd == "recall":
            # Atomic replacements allow a read-only snapshot without blocking running checks.
            return recall(load(), x.id, x.cwd)
        if x.cmd == "checkpoint":
            note = read_note()
        if x.cmd in ("admit", "start"):
            root, fp = fingerprint(os.path.abspath(x.cwd))
            lock, data = locked_data()
            if x.id in data["tasks"]:
                raise ValueError("task already admitted")
            data["tasks"][x.id] = {
                "project": x.project,
                "worktree": root,
                "state": "PLANNING" if x.cmd == "start" else "ADMITTED",
                "created": now(),
                "updated": now(),
                "questions": x.question,
                "checks": {},
                "fingerprint": fp,
            }
            save(data)
            print(x.id)
            return 0
        lock, data = locked_data()
        if x.cmd == "lessons":
            for l in data["lessons"]:
                if l["project"] == x.project:
                    print(l["text"])
            return 0
        t = task(data, x.id)
        if x.cmd in ("checkpoint", "forget"):
            operation_lock = task_lock(x.id)
            if x.cmd == "forget":
                t.pop("checkpoint", None)
            else:
                if t["state"] == "DELIVERED":
                    raise ValueError("task already delivered")
                root, fp = fingerprint(t["worktree"])
                if root != t["worktree"]:
                    raise ValueError("worktree root changed")
                t["checkpoint"] = {
                    "note": note,
                    "at": now(),
                    "fingerprint": fp,
                    "branch": branch(root),
                }
            save(data)
            return 0
        if x.cmd in ("status", "receipt"):
            identity, error = inspect_receipt(t)
            fp = None if error else identity["fingerprint"]
            view = dict(t)
            view.pop("checkpoint", None)
            view["checks"] = {
                n: {
                    **c,
                    "current": bool(
                        fp
                        and c.get("fingerprint") == fp
                        and c.get("ok")
                        and c.get("current")
                    ),
                }
                for n, c in public_checks(t).items()
            }
            if x.cmd == "receipt":
                checks = {name: c["current"] for name, c in view["checks"].items()}
                valid = (
                    t["state"] == "DELIVERED" and bool(checks) and all(checks.values())
                )
                result = {
                    "task": x.id,
                    "state": t["state"],
                    "checks": checks,
                    "current": valid,
                }
                if x.explain or limit:
                    result["reason"] = (
                        "not_delivered"
                        if t["state"] != "DELIVERED"
                        else ("current" if valid else error or "check_not_current")
                    )
                    result["evidence"] = {
                        n: explain_check(c, identity, error)
                        for n, c in t["checks"].items()
                    }
                if limit:
                    current = file_state(t["worktree"], identity) if not error else None
                    for n, c in t["checks"].items():
                        result["evidence"][n]["files"] = changed_files(
                            t["worktree"], c, identity, current, limit
                        )
                print(json.dumps(result))
                return 0 if valid else 1
            print(json.dumps(view, indent=2))
            return 0
        if "queue" in t and x.cmd == "resume":
            raise ValueError("inspect and requeue blocked queue tasks explicitly")
        if x.cmd == "resume":
            if not pathlib.Path(t["worktree"]).is_dir():
                raise ValueError("checkout is missing")
            if t["state"] != "BLOCKED":
                raise ValueError("only BLOCKED tasks can resume")
            t.update(state="IMPLEMENTING", updated=now())
            t.pop("blocker", None)
            save(data)
            print(
                json.dumps(
                    {
                        **{k: v for k, v in t.items() if k != "checkpoint"},
                        "checks": public_checks(t),
                    },
                    indent=2,
                )
            )
            return 0
        if x.cmd == "phase":
            operation_lock = task_lock(x.id)
            if (
                "queue" in t
                and t["state"] in ("PLANNING", "BLOCKED")
                and x.state != "BLOCKED"
            ):
                raise ValueError("use take, dispatch or requeue for queued tasks")
            if x.state not in TRANSITIONS[t["state"]]:
                raise ValueError("invalid phase transition")
            if x.state == "VERIFYING" and not t["checks"]:
                raise ValueError("declare checks before VERIFYING")
            if x.state == "DELIVERED":
                root, fp = fingerprint(t["worktree"])
                if "queue" in t and (
                    t["worktree"] != root or branch(root) != t["queue"]["branch"]
                ):
                    raise ValueError("queue worktree changed")
                if not t["checks"] or not all(
                    c.get("ok") and c.get("current") and c.get("fingerprint") == fp
                    for c in t["checks"].values()
                ):
                    raise ValueError(
                        "DELIVERED requires passing declared checks on current tree"
                    )
                t["delivered_at"] = now()
            t.update(state=x.state, updated=now())
            if x.state == "BLOCKED":
                t["blocker"] = x.reason
        elif x.cmd == "defer":
            t["questions"].append(x.question)
        elif x.cmd in ("declare", "check", "recheck"):
            cmd = x.argv[1:] if x.argv and x.argv[0] == "--" else x.argv
            if x.cmd == "declare" and not cmd:
                raise ValueError("provide argv after --")
            if x.cmd == "declare":
                if t["state"] in ("VERIFYING", "DELIVERED"):
                    raise ValueError("cannot declare checks in this phase")
                if x.name in t["checks"] and t["checks"][x.name].get(
                    "argv_digest"
                ) != argv_digest(cmd):
                    raise ValueError("check name already declared with different argv")
                t["checks"].setdefault(
                    x.name,
                    {
                        "argv_digest": argv_digest(cmd),
                        "attempts": 0,
                        "ok": False,
                        "current": False,
                    },
                )
            else:
                if x.name not in t["checks"]:
                    raise ValueError("check must be declared first")
                if x.cmd == "recheck":
                    if "queue" not in t or t["state"] != "DELIVERED":
                        raise ValueError("only delivered queue tasks can be rechecked")
                    if any(
                        other["state"] in ("IMPLEMENTING", "VERIFYING")
                        and owner_queue.overlap(other["worktree"], t["worktree"])
                        for other in data["tasks"].values()
                    ):
                        raise ValueError("worktree reserved")
                elif t["state"] != "VERIFYING":
                    raise ValueError("checks require VERIFYING phase")
                if not cmd:
                    raise ValueError("provide argv after --")
                rec = t["checks"][x.name]
                if argv_digest(cmd) != rec.get("argv_digest"):
                    raise ValueError("check argv differs from declaration")
                operation_lock = task_lock(x.id)
                root, identity = snapshot(t["worktree"])
                before = identity["fingerprint"]
                if root != t["worktree"] or (
                    "queue" in t and branch(root) != t["queue"]["branch"]
                ):
                    raise ValueError("worktree changed")
                previous_outcome = rec.get("outcome")
                rec.update(
                    current=False,
                    ok=False,
                    outcome="running",
                    identity=identity,
                    file_state=file_state(root, identity),
                    fingerprint=before,
                    time=None,
                )
                if rec.get("tree") != before:
                    rec["attempts"] = 0
                    rec["tree"] = before
                if rec["attempts"] >= 3:
                    raise ValueError("retry limit reached for this check on this tree")
                save(data)
                fcntl.flock(lock, fcntl.LOCK_UN)
                os.close(lock)
                try:
                    result = subprocess.run(
                        cmd,
                        cwd=t["worktree"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=TIMEOUT,
                        check=False,
                    )
                    rc = result.returncode
                    outcome = "passed" if rc == 0 else "nonzero_exit"
                except subprocess.TimeoutExpired:
                    rc, outcome = 124, "timeout"
                except OSError:
                    rc, outcome = 127, "launch_error"
                lock, data = locked_data()
                t = task(data, x.id)
                rec = t["checks"][x.name]
                after = receipt_tree(t)
                if rc == 0 and before != after:
                    outcome = "tree_changed"
                passed = outcome == "passed"
                history = rec.setdefault("history", [])
                history.append(
                    [
                        now(),
                        outcome,
                        bool(rec.get("attempts") and previous_outcome != "passed"),
                    ]
                )
                del history[:-32]
                rec.update(
                    attempts=rec.get("attempts", 0) + (not passed),
                    outcome=outcome,
                    ok=passed,
                    current=passed,
                    fingerprint=before,
                    time=now(),
                )
                save(data)
                print(f"{x.name}: {'PASS' if rec['ok'] else 'FAIL'}")
                if not rec["ok"]:
                    print(outcome, file=sys.stderr)
                    return 1
        elif x.cmd == "retro":
            data["lessons"].append(
                {
                    "project": t["project"],
                    "task": x.id,
                    "checks": len(t["checks"]),
                    "text": x.lesson,
                    "time": now(),
                }
            )
        t["updated"] = now()
        save(data)
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        print(str(e), file=sys.stderr)
        return 1
    finally:
        if "operation_lock" in locals():
            os.close(operation_lock)


if __name__ == "__main__":
    raise SystemExit(main())
