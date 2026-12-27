# Changelog

## 0.2.0 · 2026-12-27

- Added `git-receipt run NAME -- COMMAND` and `git-receipt show NAME --explain` for Git checkouts without Goose. Keep the executable and its sibling `control` directory together.
- Added `goose-owner-task receipt TASK_ID --explain` to compare recorded and live fingerprints, committed Git tree IDs and changed inputs. Compact receipts still work.
- Added a [walkthrough](https://oleg-koval.github.io/goose-owner/#snapshots) and `/usr/bin/python3 tools/demo.py --explain` to show why one edit makes a pass stale without changing the commit.
- Added Homebrew setup, a three-minute tutorial and an opt-in [upgrade and rollback guide](https://github.com/oleg-koval/goose-owner/blob/v0.2.0/UPGRADE.md) for existing public profiles.

## 0.1.0 · 2026-12-23

First public release of Goose Owner, an independent macOS profile for the Goose CLI.

- Check whether a passing result still matches the Git tree. Try `/usr/bin/python3 tools/demo.py` without a model or sign-in.
- Resume checkpointed work, coordinate tasks, and review stale evidence in the morning report.
- Configure 15 recipes, six role descriptions and local feedback preferences.
- Optionally schedule briefings and explicitly approved, isolated overnight candidates. No unattended work is enabled by installation.

Read [the security notes](https://github.com/oleg-koval/goose-owner/blob/main/SECURITY.md) before installation. The local verification suite uses stand-in workers, not live model calls.
