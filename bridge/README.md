# goose-owner local plugin

Small local helpers for Goose: lifecycle metadata, a best-effort shell guard, and opt-in scheduled text briefings. Parent setup/installation is intentionally separate; nothing here activates launchd.

## Plugin

Install this directory as a Goose plugin using the parent installer's normal plugin path. `hooks/hooks.json` uses `/usr/bin/python3` and quotes `${PLUGIN_ROOT}` for each command. Lifecycle records contain event name and UTC timestamp. Tool events with IDs add an opaque session-scoped call digest and an allowlisted tool kind. Failures get a coarse category only; no raw identifiers or error text. Matchers are anchored to the exact Goose tool names `shell`, `write`, and `edit`. `GOOSE_OWNER_STATE` overrides the default `~/.local/state/goose-owner`; files are private and rotate at 64 KiB. Existing state directory permissions are left untouched.

The `PreToolUse` hook matches Goose's bare `shell` tool name and blocks obvious destructive command spellings, including `rm -fr` and `rm -rf`. Shell text is inherently difficult to parse: aliases, scripts, quoting, other tools, and novel commands can bypass it. This is a guardrail, not a sandbox or security boundary. Do not rely on it for isolation or authorization.

No prompt, tool input/output, or payload labels are written to lifecycle reports. Agterm is opt-in: with `AGTERM_ENABLED=1` and a valid `AGTERM_SESSION_ID`, prompt submission sets `active`, while Stop and SessionEnd set `idle`. The explicit CLI supports `blocked` and `completed`. Calls only set session status; they never select, focus, or notify.

## Local briefing schedule

`/usr/bin/python3 generate_launchd.py` writes morning (08:00), overnight (23:00) and night-run (01:00) plists into the state directory. It does not load them. Both reports include the task morning summary and lifecycle failure count, with distinct report names/headings. The helper does not inspect the launchd working directory or execute queued tasks. Each report retains at most its current and `.1` rotated file; report write failures return a nonzero exit status.

## Check

Run `python3 -m unittest -v` from this directory. Tests use temporary state directories.

Only night-run calls the installed controller's `night run`, with RunAtLoad off. The morning text adds `night status` metadata (date, outcome, task IDs and review folder), never the objective or worker transcript. The two briefing helpers do not execute tasks. `./schedule` in the parent directory registers the jobs; `./disable-schedule` retires all three. Cancel pending approvals separately.
