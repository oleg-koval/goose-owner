#!/usr/bin/env python3
"""Write three opt-in launchd plists under the chosen private state directory."""

import os
import plistlib
from pathlib import Path

state = Path(
    os.environ.get("GOOSE_OWNER_STATE", Path.home() / ".local/state/goose-owner")
)
script = Path(__file__).resolve().parent / "owner.py"
state.mkdir(parents=True, exist_ok=True, mode=0o700)
for name, hour in (("morning", 8), ("overnight", 23), ("night-run", 1)):
    value = {
        "Label": f"local.goose-owner.{name}",
        "ProgramArguments": ["/usr/bin/python3", str(script), "briefing", name],
        "EnvironmentVariables": {"GOOSE_OWNER_STATE": str(state)},
        "StartCalendarInterval": {"Hour": hour, "Minute": 0},
        "RunAtLoad": False,
    }
    if name == "night-run":
        controller = Path.home() / ".local/share/goose-owner/control/control.py"
        value["ProgramArguments"] = [
            "/usr/bin/python3",
            "-B",
            str(controller),
            "night",
            "run",
        ]
        value["EnvironmentVariables"]["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    (state / f"local.goose-owner.{name}.plist").write_bytes(plistlib.dumps(value))
print(state)
