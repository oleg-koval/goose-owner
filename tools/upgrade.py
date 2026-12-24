#!/usr/bin/env python3
"""Migrate matching public installs only. No configuration or ledger migration."""

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def directory(path):
    require(path.is_dir() and path.resolve() == path, f"Unsafe path component: {path}")


def regular(path):
    directory(path.parent)
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
        f"Expected single regular file: {path}",
    )
    return info


def read(path):
    regular(path)
    return path.read_bytes()


def check_profile():
    directory(install.BASE)
    directory(install.BIN)
    regular(install.CONFIG / "config.yaml")
    for link, target in install.LINKS.items():
        path = install.BIN / link
        require(
            path.is_symlink() and os.readlink(path) == str(install.BASE / target),
            f"Public launcher is not the expected symlink: {path}",
        )
    for job in ["morning", "overnight", "night-run"]:
        require(
            not os.path.lexists(
                install.HOME / f"Library/LaunchAgents/local.goose-owner.{job}.plist"
            ),
            "Disable Owner scheduling first",
        )
    for root in {
        install.HOME / ".local/state/goose-owner",
        Path(
            os.environ.get(
                "GOOSE_OWNER_STATE", install.HOME / ".local/state/goose-owner"
            )
        ),
    }:
        plan = root / "night.json"
        if os.path.lexists(plan):
            require(
                json.loads(read(plan)).get("status")
                in {
                    "cancelled",
                    "expired",
                    "finished",
                    "paused",
                    "interrupted_review_required",
                    "budget_reached",
                },
                "Resolve the overnight plan before upgrading",
            )


def replace(path, data, mode):
    directory(path.parent)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def run(old, rollback, apply):
    check_profile()
    settings = read(install.ROOT / "settings.json")
    require(
        json.loads(read(old / "settings.json")) == json.loads(settings),
        "Settings or layout changed; manual migration required",
    )
    files, _ = install.layout(json.loads(settings))
    before, after = (install.ROOT, old) if rollback else (old, install.ROOT)
    changes = {}
    for name, path in files.items():
        current = read(path)
        require(current == read(before / name), f"Managed file drift; refusing: {name}")
        mode = stat.S_IMODE(path.stat().st_mode)
        require(
            mode == (0o700 if name in install.EXECUTABLES else 0o600),
            f"Unexpected permissions: {name}",
        )
        proposed = read(after / name)
        if current != proposed:
            changes[name] = (current, proposed, mode)
    backups = install.BASE / ".upgrade-backups"
    if os.path.lexists(backups):
        directory(backups)
    print(
        ("Apply" if apply else "Dry run")
        + f": {len(changes)} changed / {len(files)} managed files"
    )
    for name in changes:
        print(name)
    if not apply or not changes:
        return
    backups.mkdir(mode=0o700, exist_ok=True)
    directory(backups)
    snapshot = Path(tempfile.mkdtemp(dir=backups, prefix="before-"))
    print(f"Backup: {snapshot}", flush=True)
    for name, (current, _, mode) in changes.items():
        dest = snapshot / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(current)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        require(read(dest) == current, "Backup verification failed")
    written = []
    try:
        check_profile()
        for name, (current, proposed, mode) in changes.items():
            path = files[name]
            require(read(path) == current, f"Concurrent change to {name}")
            replace(path, proposed, mode)
            written.append(name)
            require(read(path) == proposed, f"Write verification failed for {name}")
    except BaseException:
        for name in reversed(written):
            current, proposed, mode = changes[name]
            require(
                read(files[name]) == proposed,
                f"Recovery conflict: {name}; inspect {snapshot}",
            )
            replace(files[name], current, mode)
        raise
    print("Rollback complete." if rollback else "Upgrade complete.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from",
        dest="previous",
        type=Path,
        required=True,
        help="trusted previous release directory",
    )
    parser.add_argument(
        "--rollback", action="store_true", help="reverse this exact source pair"
    )
    parser.add_argument(
        "--apply", action="store_true", help="write changes (default: preview)"
    )
    args = parser.parse_args()
    old = Path(os.path.abspath(args.previous))
    directory(old)
    directory(install.BASE)
    lock = install.BASE / ".upgrade.lock"
    require(not os.path.lexists(lock), "Operation locked; inspect the previous run")
    os.umask(0o077)
    if args.apply:
        lock.mkdir(mode=0o700)
    try:
        run(old, args.rollback, args.apply)
    finally:
        if args.apply:
            lock.rmdir()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"Refused: {error}") from None
