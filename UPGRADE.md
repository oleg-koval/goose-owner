# Upgrade an existing public installation

Use this only for an unmodified public Goose Owner **managed file layout**. A configured provider is fine. Personal builds, custom launchers, changed settings templates, added or removed managed paths and database/schema migrations are outside this tool's scope. Never run the fresh installer over an existing installation.

1. Keep both reviewed source trees: the exact old folder (e.g. the verified v0.1.0 ZIP, with your original settings template) and the new checkout. Run `./verify` in the new checkout before upgrading. Inspect their diff. An archive checksum detects corruption, not an untrusted author.
2. Close Owner sessions and stop all workers. Check `goose-owner-task night status`, resolve any pending/running plans yourself and disable any installed Owner schedule using the matching `./disable-schedule`. The upgrader refuses the standard job plists and unresolved plans, but cannot detect every process or custom scheduler. It never schedules or cancels work. Make an independent private backup before applying.
3. From the **new** checkout, with both directories unchanged, run:

```bash
OLD="$HOME/Downloads/goose-owner-0.1.0"  # replace with the actual prior source
/usr/bin/python3 -B tools/upgrade.py --from "$OLD"
# Inspect the list. Only then:
/usr/bin/python3 -B tools/upgrade.py --from "$OLD" --apply
goose-owner --version
```

Expect zero changed files when only docs, tests or packaging changed. `--from` names the previous source, not a backup or your live profile. Use physical paths without symlinks. The tool compares the managed files to that source, checks file types, permissions and launcher links, and refuses drift. It never imports or rewrites `config.yaml`, task history, credentials or user launchers. It does not merge changes to settings or migrate user data.

## Reverse that exact upgrade

Keep **both** trusted trees. In the same new checkout, stop work again and preview the reverse comparison:

```bash
/usr/bin/python3 -B tools/upgrade.py --from "$OLD" --rollback
/usr/bin/python3 -B tools/upgrade.py --from "$OLD" --rollback --apply
```

Rollback restores managed files from the old source only if the live managed files match the newer source. No automatic downgrade of data. Both directions create private copies of changed files under `~/.local/share/goose-owner/.upgrade-backups/before-*` before replacing anything. Keep the printed path for manual recovery.

An exclusive directory lock coordinates upgrades, **not other writers**. Each file is replaced atomically. Ordinary write failures trigger restoration of already replaced files, but a crash, disk failure or concurrent writer can leave mixed versions. Do not start workers or remove a stale `.upgrade.lock` blindly. Compare the live paths to both trees and the printed backup, recover from your private backup if needed, and clear the lock only after confirming no process remains and the installation is consistent. Re-enable scheduling separately only after review.
