# Changelog

## 0.6.0 · 2027-01-02

- Standalone receipts can now check explicitly declared runtime inputs with `--runtime LABEL`. Checkout-only checks remain the default. (#8)
- Fixed task recall for worktree paths ending in whitespace. (#7)

## 0.5.0 · 2026-12-30

- Added `git receipt warn` for local work and `git receipt gate` for CI. The Linux job now checks that the standalone test pass still applies to the candidate commit after the demo.

## 0.4.0 · 2026-12-29

- Added `--files` to standalone `show` and Owner `receipt`. See up to ten changed paths per check, or set `--limit`. Scoped checks list in-scope paths first. Default output and verification rules are unchanged.

## 0.3.0 · 2026-12-28

- Added `git receipt compare --base main` to check whether the paths your branch changed already match the base. This does not establish merge or deployment history.
- Added `git receipt recheck NAME -- COMMAND`. Supply the original arguments and scopes to rerun a check. No stored command runs automatically.
- Added repeatable `--scope` options for standalone checks. Whole-checkout verification remains the default.
- Tested the standalone CLI on Linux and macOS. The full profile remains macOS-only. Try `python3 -B tools/receipt-demo.py` or [walk through the example](https://oleg-koval.github.io/goose-owner/#standalone).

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
