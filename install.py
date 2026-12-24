#!/usr/bin/env python3
"""Install reviewed sources into a fresh user profile. No existing config import."""

import argparse
import json
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
BASE = HOME / ".local/share/goose-owner"
BIN = HOME / ".local/bin"
CONFIG = BASE / "profile/config"
PLUGIN = BASE / "profile/.agents/plugins/goose-owner"
LINKS = {
    "goose-owner": "goose-owner",
    "goose-owner-task": "control/control.py",
    "goose-owner-insights": "control/insights.py",
}
EXECUTABLES = {"goose-owner", "control/control.py", "insights.py", "bridge/owner.py"}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def source(name):
    path = ROOT / name
    require(
        path.is_file() and path.resolve() == path, f"Missing or linked source: {name}"
    )
    return path


def layout(settings):
    require(
        settings["schema"] == 1 and isinstance(settings["hooks"], bool),
        "Unsupported settings",
    )
    config = settings["goose"].copy()
    require(
        set(config)
        == {
            "GOOSE_MODE",
            "GOOSE_TELEMETRY_ENABLED",
            "GOOSE_THINKING_EFFORT",
            "extensions",
        }
        and config["GOOSE_MODE"] == "smart_approve",
        "Check Goose defaults",
    )
    config["slash_commands"] = []
    files = {
        "goose-owner": BASE / "goose-owner",
        "insights.py": BASE / "control/insights.py",
        "workflows/persistent.md": CONFIG / "persistent.md",
        "workflows/hints.md": CONFIG / ".goosehints",
    }
    for name in ["control.py", "night.py", "owner_queue.py", "README.md"]:
        files["control/" + name] = BASE / "control" / name
    for group in ("commands", "roles"):
        names = settings[group]
        require(
            isinstance(names, list) and len(names) == len(set(names)),
            "Use a list of distinct names",
        )
        for name in names:
            require(re.fullmatch("[a-z][a-z0-9-]*", name), "Invalid name")
            if group == "commands":
                target = CONFIG / "recipes" / (name + ".yaml")
                files["workflows/recipes/" + name + ".yaml"] = target
                config["slash_commands"].append(
                    {"command": name, "recipe_path": str(target)}
                )
            else:
                files["workflows/roles/" + name + ".md"] = (
                    CONFIG / "agents" / (name + ".md")
                )
    if settings["hooks"]:
        config["plugins"] = {str(PLUGIN): {"enabled": True}}
        for name in [
            "owner.py",
            "generate_launchd.py",
            "README.md",
            "plugin.json",
            "hooks/hooks.json",
        ]:
            files["bridge/" + name] = PLUGIN / name
    return files, config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="validate the source without installing"
    )
    args = parser.parse_args()
    settings = json.loads(source("settings.json").read_text())
    files, config = layout(settings)
    for name in files:
        source(name)
    print(
        f"Validated {len(settings['commands'])} recipes and {len(settings['roles'])} roles. Hooks: {settings['hooks']}."
    )
    if args.check:
        return
    require(
        shutil.which("goose") or os.environ.get("GOOSE_OWNER_BIN"),
        "Install Goose first",
    )
    for target in [BASE, HOME / ".local/state/goose-owner", *(BIN / k for k in LINKS)]:
        require(
            not os.path.lexists(target), f"Refusing to overwrite or reuse: {target}"
        )
    os.umask(0o077)
    BASE.mkdir(parents=True, mode=0o700)
    for name, target in files.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(source(name).read_bytes())
        if name in EXECUTABLES:
            target.chmod(0o700)
    # JSON is a YAML subset. Serialize paths, never interpolate shell input.
    with (CONFIG / "config.yaml").open("x") as out:
        json.dump(config, out, indent=2)
    BIN.mkdir(parents=True, exist_ok=True)
    for name, relative in LINKS.items():
        (BIN / name).symlink_to(BASE / relative)
    print(
        "Installed. Add ~/.local/bin to PATH and run goose-owner configure. No jobs registered."
    )


if __name__ == "__main__":
    main()
