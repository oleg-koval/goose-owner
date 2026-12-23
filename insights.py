#!/usr/bin/env python3
"""Local evidence reports and opt-in, fixed Owner preferences."""

import argparse
import fcntl
import hashlib
import json
import os
import secrets
import tempfile
import time
from collections import Counter
from pathlib import Path
from statistics import median

state = Path(
    os.environ.get("GOOSE_OWNER_STATE", Path.home() / ".local/state/goose-owner")
)
path = state / "tasks.json"
data = json.loads(path.read_text()) if path.exists() else {}
tasks = data.get("tasks", {})


def overview():
    counts = Counter(task["state"] for task in tasks.values())
    print("Tasks:", len(tasks), dict(sorted(counts.items())))
    print(
        "Deferred questions:", sum(len(t.get("questions", [])) for t in tasks.values())
    )
    print("Recorded project lessons:", len(data.get("lessons", [])))
    failed = Counter()
    for task in tasks.values():
        for name, check in task.get("checks", {}).items():
            if check.get("attempts", 0):
                failed[name] += check["attempts"]
    for name, count in failed.most_common(5):
        print(
            "Review recurring check" if count >= 2 else "Failed attempt",
            json.dumps(name),
            count,
        )


def weekly(advice=False):
    import sqlite3
    from contextlib import closing
    from datetime import datetime

    end = int(time.time())
    start = end - 7 * 86400
    db = Path.home() / ".local/share/goose-owner/profile/data/sessions/sessions.db"
    try:
        with closing(
            sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as conn:
            row = conn.execute(
                """SELECT count(*), count(distinct u.session_id),
                sum(u.input_tokens), sum(u.output_tokens), sum(u.cache_read_tokens), sum(u.is_compaction)
                FROM usage_ledger u JOIN sessions s ON s.id=u.session_id
                WHERE s.session_type='user' AND u.created_timestamp BETWEEN ? AND ?""",
                (start, end),
            ).fetchone()
        print(
            "7d user usage:",
            dict(
                zip(
                    (
                        "entries",
                        "sessions",
                        "input",
                        "output",
                        "cache_reads",
                        "compactions",
                    ),
                    row,
                )
            ),
        )
    except sqlite3.Error:
        print("7d user usage unavailable")
    categories = Counter()
    for suffix in ("", ".1"):
        log = state / ("lifecycle-failures.jsonl" + suffix)
        if not log.is_file():
            continue
        for line in log.read_text().splitlines():
            try:
                event = json.loads(line)
                if start <= datetime.fromisoformat(event["at"]).timestamp() < end + 1:
                    category = event.get("category")
                    categories[
                        category
                        if category
                        in ("timeout", "permission", "missing", "exit", "other")
                        else "unknown"
                    ] += 1
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
    print("7d retained hook failures:", dict(categories))
    if advice:
        for category, tip in {
            "exit": "Inspect the first failing exit and reproduce locally before retrying.",
            "timeout": "Time the slow check separately before repeating a full run.",
            "missing": "Check tool availability and working directory before starting.",
            "permission": "Check authorization and paths; do not broaden permissions.",
        }.items():
            if categories[category] >= 2:
                print(f"Hook signal: {category} x{categories[category]}. {tip}")
        print(
            "Hook counts are retained events, not distinct bugs. Usage is not quota or attributable retry cost."
        )


RULES = {
    "concise": "Lead with the result, evidence and unresolved decisions. Skip routine narration.",
    "batch-questions": "Group nonblocking questions at handoff. Keep all approval gates.",
    "focused-checks": "Reproduce a failure with a focused check before repeating the required suite.",
    "tool-preflight": "Confirm the local tool version and working directory before the first check.",
    "small-context": "Read relevant excerpts first; summarize completed work before requesting more context.",
    "review-first": "Review the actual change and list defects before suggesting follow-up work.",
}


def metrics():
    now = int(time.time())
    failures = Counter()
    retries = 0
    checks = 0
    routes = {k: Counter() for k in ("lead", "codex")}
    durations = {name: [] for name in routes}
    excluded = 0
    for task in tasks.values():
        for check in task.get("checks", {}).values():
            for stamp, outcome, retry in check.get("history", []):
                if now - 604800 <= stamp <= now:
                    checks += 1
                    retries += int(retry is True)
                    if outcome in (
                        "nonzero_exit",
                        "timeout",
                        "launch_error",
                        "tree_changed",
                    ):
                        failures[outcome] += 1
        q = task.get("queue", {})
        worker = q.get("worker")
        if worker in routes and q.get("attempts") == 1:
            routes[worker][task["state"]] += 1
            start, end = q.get("assigned_at"), task.get("delivered_at")
            if (
                task["state"] == "DELIVERED"
                and isinstance(start, int)
                and isinstance(end, int)
                and 0 < start <= end <= now
            ):
                durations[worker].append(end - start)
        elif q.get("attempts"):
            excluded += 1
    print(f"7d retained check runs: {checks}; same-tree retries: {retries}")
    for key, count in failures.most_common():
        print(f"{key}: {count}")
        if count >= 2:
            print(
                {
                    "nonzero_exit": "Try focused-checks; inspect failing checks before a full rerun.",
                    "timeout": "Measure the slowest step locally.",
                    "launch_error": "Try tool-preflight; verify dependencies first.",
                    "tree_changed": "Inspect test artifacts and concurrent writers before rerunning.",
                }[key]
            )
    print("All-time single-assignment queue snapshot (recorded DELIVERED / assigned):")
    for name, c in routes.items():
        total = sum(c.values())
        print(
            f"{name}: {c['DELIVERED']}/{total}; blocked {c['BLOCKED']}; open {total - c['DELIVERED'] - c['BLOCKED']}"
            if total
            else f"{name}: no sample"
        )
        if durations[name]:
            print(
                f"  Assignment to delivery, including review/wait: median {median(durations[name]):g}s (n={len(durations[name])})"
            )
    print(
        f"Excluded multi-assignment, overnight or unclassified: {excluded}. Not current receipts or proof of delegation benefit."
    )


def read_preferences():
    p = state / "learning.json"
    if p.is_symlink():
        raise ValueError
    if not p.exists():
        return {"feedback": {}, "active": [], "previous": None, "revision": ""}
    d = json.loads(p.read_bytes())
    if (
        not isinstance(d, dict)
        or set(d) != {"feedback", "active", "previous", "revision"}
        or not isinstance(d["revision"], str)
        or not isinstance(d["feedback"], dict)
    ):
        raise ValueError
    for items in (d["active"], d["previous"] if d["previous"] is not None else []):
        if (
            not isinstance(items, list)
            or len(items) != len(set(items))
            or not set(items) <= RULES.keys()
        ):
            raise ValueError
    for rule, ids in d["feedback"].items():
        if (
            rule not in RULES
            or not isinstance(ids, list)
            or not all(isinstance(i, str) for i in ids)
        ):
            raise ValueError
    return d


def store(d):
    d["revision"] = secrets.token_hex(16)
    with tempfile.NamedTemporaryFile(dir=state, mode="w", delete=False) as out:
        json.dump(d, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, state / "learning.json")


def render(active):
    return (
        "\n".join(f"{key}: {RULES[key]}" for key in active) or "No active preferences."
    )


def support(d, rule):
    return len(
        set(d["feedback"].get(rule, []))
        & {hashlib.sha256(k.encode()).hexdigest() for k in tasks}
    )


def proposal(d, rule):
    count = support(d, rule)
    if count < 2 or rule in d["active"]:
        raise ValueError
    candidate = [*d["active"], rule]
    text = render(candidate)
    if (
        len(text) > 800
        or len(text.splitlines()) != len(candidate)
        or not text.startswith(render(d["active"]) if d["active"] else "")
    ):
        raise ValueError
    view = {"distinct_tasks": count, "before": render(d["active"]), "after": text}
    view["token"] = hashlib.sha256(
        json.dumps([d, view], sort_keys=True).encode()
    ).hexdigest()
    return view


def update(args):
    d = read_preferences()
    if args.feedback:
        tid, rule = args.feedback
        if tid not in tasks or rule not in RULES:
            raise ValueError
        ids = d["feedback"].setdefault(rule, [])
        key = hashlib.sha256(tid.encode()).hexdigest()
        if key not in ids:
            ids.append(key)
            store(d)
        print(f"{rule}: {support(d, rule)} distinct tasks")
        return
    if args.activate:
        rule, token = args.activate
        if rule not in RULES or proposal(d, rule)["token"] != token:
            raise ValueError
        d["previous"] = d["active"]
        d["active"] = [*d["active"], rule]
    elif args.rollback:
        if d["previous"] is None:
            raise ValueError
        d["active"], d["previous"] = d["previous"], None
    elif args.forget:
        d["feedback"].pop(args.forget, None)
        d["active"] = [k for k in d["active"] if k != args.forget]
        d["previous"] = None
    store(d)
    print(render(d["active"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    for flag in ("week", "learn", "active", "rollback"):
        group.add_argument("--" + flag, action="store_true")
    group.add_argument("--feedback", nargs=2, metavar=("TASK", "RULE"))
    group.add_argument("--activate", nargs=2, metavar=("RULE", "TOKEN"))
    for flag in ("preview", "forget"):
        group.add_argument("--" + flag, choices=RULES)
    args = parser.parse_args()
    if args.feedback or args.activate or args.forget or args.rollback:
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (state / "learning.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            update(args)
    elif args.learn or args.active or args.preview:
        d = read_preferences()
        if args.preview:
            print(json.dumps(proposal(d, args.preview), indent=2))
        elif args.active:
            print(render(d["active"]))
        else:
            weekly(advice=True)
            metrics()
            print("Owner preferences:")
            for rule in RULES:
                count = support(d, rule)
                status = (
                    "active"
                    if rule in d["active"]
                    else "preview available"
                    if count >= 2
                    else "inactive"
                )
                print(f"{rule}: {count} distinct feedback tasks; {status}")
    else:
        overview()
        if args.week:
            weekly()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError):
        raise SystemExit(
            "Unavailable or invalid evidence, preference state or approval. Check --help and preview again."
        ) from None
