![Goose Owner — Still passing after that edit? Check the receipt.](docs/assets/social-card.png)

<p align="center"><img src="docs/assets/logo.svg" alt="" width="64" /></p>
<h1 align="center">Goose Owner</h1>
<p align="center"><strong>Know which checks still apply to the code in front of you.</strong></p>
<p align="center">
  <a href="https://github.com/oleg-koval/goose-owner/actions/workflows/checks.yml"><img src="https://github.com/oleg-koval/goose-owner/actions/workflows/checks.yml/badge.svg?branch=main" alt="Checks on main" /></a>
  <a href="https://github.com/oleg-koval/goose-owner/releases/latest"><img src="https://img.shields.io/github/v/release/oleg-koval/goose-owner" alt="Latest release" /></a>
</p>

Goose Owner is a separate engineering profile for the Goose CLI. It records the checkout behind a passing check and flags later edits, even when the commit stays the same. You can also [use the receipt CLI without Goose](#receipts-without-goose).

[Three-minute demo](#three-minute-demo) · [Homebrew](#homebrew-on-macos) · [Discussions](https://github.com/oleg-koval/goose-owner/discussions) · [Download](https://github.com/oleg-koval/goose-owner/releases/latest) · [Try the demo](#try-the-demo) · [Install](#install-in-a-new-profile) · [Commands](#a-normal-day) · [Safety](SECURITY.md) · [Controller guide](control/README.md)

![A passing receipt becomes stale after one edit, without rerunning the test](docs/assets/receipt.gif)

[Watch the 30-second demo](https://oleg-koval.github.io/goose-owner/#watch) · [Read the transcript](https://oleg-koval.github.io/goose-owner/#transcript)

## Three-minute demo

1. **Get the files.** Use [Homebrew](#homebrew-on-macos) or [verify and unpack the ZIP](#verify-the-download). The demo needs macOS, Git and `/usr/bin/python3`, not an AI account. Just browsing? [Step through the snapshots](https://oleg-koval.github.io/goose-owner/#snapshots).
2. **Run one command.** Run `goose-owner-demo` with Homebrew, or `/usr/bin/python3 tools/demo.py` in the extracted ZIP. Neither installs a profile.
3. **Compare the two `search-api` receipts.** Look for `unit: PASS`, then `current: true`. Changing `ready` to `draft` leaves the task delivered but flips `current` to `false` (receipt exit 1). The demo itself should exit successfully. In the morning report, find the stale check and the separate blocked release.

## Receipts without Goose

The standalone CLI runs on macOS and Linux with Git and Python 3.9+. The full Goose Owner profile still requires macOS. Try `python3 -B tools/receipt-demo.py` from the extracted folder to run a [temporary example](https://oleg-koval.github.io/goose-owner/#standalone) without touching your project.

[Verify and extract the ZIP](#verify-the-download). Keep `git-receipt` beside the `control` directory. If the full path contains `:`, move the whole folder to a path without colons first. The shell treats colons as separators in `PATH`.

Inside `goose-owner-0.6.0`, run `export PATH="$PWD:$PATH"` to put this version ahead of older copies for this shell. Switch to a trusted Git repository with at least one commit. Check that `command -v git-receipt` points to the extracted executable before running a test. For example, in a Python project with unittest tests:

```bash
git-receipt run unit -- python3 -B -m unittest discover
git-receipt show unit --explain
```

Edit a tracked file and run just the second line again. Compare `recorded` with `live`: `head_tree` still identifies the same committed files, but the checkout fingerprints differ. `show` exits 1 without running the tests. Restore the original checkout and the pass counts again.

`run` starts the command at the repository root without a shell. It replaces the previous result for that name before starting. Use a distinct name for each command. A pass requires exit 0 within 300 seconds and matching before/after fingerprints. Output goes to your terminal. Private receipts live under `~/.local/state/git-receipt` or an absolute `GIT_RECEIPT_STATE` outside the checkout. No Goose profile or account required.

### Which files changed?

A stale checkout test after a README edit calls for a different investigation than a change to `checkout.py`. Run `git receipt show unit --files` to see which paths changed since the check started. An edit that was already present when the check started only appears if its state changed again. It never reruns the command.

The JSON field `files.total` counts changed paths. `files.items` shows the first ten by default. Use `--files --limit 25` for a longer list. `A` means added, `M` modified (including staging or commit changes), and `D` deleted. A rename appears as a deletion and an addition. With `--scope`, paths `inside` the declared scope come first, followed by `outside` paths. Otherwise each entry says `all`. Scope describes what you declared, not what the test actually exercised.

The list never changes the verdict. For example, an empty commit can invalidate a strict receipt with zero changed files. `files: null` means the comparison is unavailable, for example on receipts from older versions or when Git no longer has the original tree.

**Privacy:** New checks record dirty paths and hashes in private local state, including outside a declared scope. Ignored untracked files are excluded. Only `--files` prints these paths. Use plain `--explain` if you plan to share the result.

### Rerun a check or limit what it covers

`show` never runs a command. To run the check again after an edit, repeat the original arguments after `--`:

```bash
git receipt recheck unit -- python3 -B -m unittest discover
```

`recheck` compares your arguments and scopes with the last run for that checkout and name. A mismatch or missing receipt exits 2 without starting the command. Use `run` to replace the declaration. Receipts store an argument digest, not a command to replay. Review the project before rerunning anything: identical arguments can execute different code after an edit or a PATH change.

By default, even a README edit invalidates the pass. If a check depends only on specific inputs, name them explicitly:

```bash
git receipt run focused --scope src --scope tests -- python3 -B -m unittest discover
git receipt show focused --explain
git receipt recheck focused --scope src --scope tests -- python3 -B -m unittest discover
```

Each `--scope` must name a literal path relative to the repository root with at least one tracked file. No globs or exclusions. The private receipt saves the paths. `show` labels scoped results and `--explain` reports `scope_count` (zero means the whole checkout), without printing the paths. A scoped fingerprint covers committed entries, tracked and staged changes, and nonignored untracked files within those paths. `head_tree` still identifies the whole committed tree, so it can change while a scoped check stays current.

Scope limits the comparison, **not** what the command can read or write. Include relevant configuration and dependencies or keep the default. Neither mode automatically checks runtime versions or ignored files. [Tell us what happened in your repo](https://github.com/oleg-koval/goose-owner/discussions/1).

### Check a runtime version

Use v0.6.0 or later throughout. If you downloaded the ZIP, [put its directory first on PATH](#receipts-without-goose) before changing repositories. A clean checkout can still run a different Python. Supply a fresh value from the environment that runs the test, not a version cached when the shell started:

```bash
with_python() {
  version=$(python3 --version) || return 2
  RECEIPT_RUNTIME_PYTHON="$version" git-receipt "$@"
}
with_python run unit --runtime PYTHON -- python3 -B -m unittest discover
with_python show unit --explain
with_python warn unit
with_python recheck unit --runtime PYTHON -- python3 -B -m unittest discover
with_python gate unit --commit "$(git rev-parse HEAD)" --runtime PYTHON -- python3 -B -m unittest discover
```

Repeat `--runtime LABEL` for additional non-secret inputs. Labels use uppercase ASCII letters, digits and underscores, start with a letter and have at most 48 characters. Supply a nonblank `RECEIPT_RUNTIME_LABEL` each time. Empty or whitespace-only output can mean a version probe failed. It counts as missing: `run` and `recheck` refuse to start, and an existing pass reports `runtime_missing`. For a known empty option list, pass an explicit value such as `flags=[]`. Run the wrapper **inside** the container if the test runs there. `show` and `warn` read the declared labels from the receipt. Missing or changed values make an otherwise current pass stale (`runtime_missing` or `runtime_changed`). Only `run` can replace the policy. `recheck` reruns the same command with the same labels and fresh values. `gate` requires the same labels and values without executing probes.

The CLI stores labels and a combined digest, not raw values. Never supply secrets. This checks caller-provided values, not the actual executable, hidden dependencies or changes during a run. Recompute the values before every check. Older clients cannot read runtime-bound passes. Checks without `--runtime` keep their existing behavior.

### Warn locally, check the merge candidate in CI

While editing, run `git receipt warn unit` from a terminal or editor task. A missing, failed or stale check prints a warning and returns 0. Invalid input or a corrupt receipt can still return 2. Use `show` for the usual nonzero status. Neither command reruns a test.

CI needs a stronger answer. A test can pass against a local edit that nobody committed. `gate` requires a current pass for the expected command, scope and full candidate commit ID, with no pending Git changes in scope. It compares arguments without executing them. Even a new commit outside the scope needs its own CI run. Older receipts without a recorded commit need a fresh `run` or `recheck`.

The [Linux job](.github/workflows/checks.yml) runs the tests, runs the demo, then checks the receipt again. To adapt it, keep the command and any `--scope` options in reviewed workflow code. In a Bash step after checkout:

```bash
set -euo pipefail
GIT_RECEIPT_STATE="$(mktemp -d)"
export GIT_RECEIPT_STATE
policy=(-- python3 -B -m unittest -q tools.test_standalone tools.test_compare)
./git-receipt run standalone "${policy[@]}"
python3 -B tools/receipt-demo.py
./git-receipt gate standalone --commit "$GITHUB_SHA" "${policy[@]}"
```

Keep both calls in the same job and checkout. Don't cache receipts or accept them from a contributor. A nonzero gate result fails the job. To block merges, require `standalone-linux` in your branch rules and require an up-to-date branch or use a merge queue. The workflow listens for `merge_group` as well as pull requests and pushes. The CLI does not change repository settings.

This catches accidental drift, not malicious code. A test running as the same user can alter the receipt or checker. Protect workflow changes with review, use isolated runners without secrets for untrusted PRs, and keep required checks in trusted infrastructure. Snapshots aren't atomic: temporary edits between reads, ignored files and runtime changes can go unnoticed.

### Does the base branch already have this fix?

Run these from your topic branch:

```bash
git receipt show unit              # Does the last pass still apply here?
git receipt compare --base main    # Do my committed changes differ from main?
```

These are independent questions. `compare` doesn’t require a receipt, run tests or update the base. Use `--base origin/main` for a remote-tracking branch after refreshing it yourself. Add `--json` for commit IDs and counts without filenames.

Suppose another PR applied your five-file fix and changed a sixth file. Comparing entire trees shows a difference. `compare` looks only at paths with net changes between the merge base and HEAD. If all five match the base tip, it reports that match. Renames count as deletion and addition. A later edit to one of those five files counts as a difference, even if the fix is still present.

- **0:** Clean checkout and no differing branch paths. This includes branches with no net changes since the merge base.
- **1:** At least one path differs or Git reports uncommitted changes, including nonignored untracked files. Review before deciding whether to open a PR.
- **2:** Comparison unavailable, for example a missing or ambiguous branch, shallow history or no unique merge base.

A match doesn’t prove a PR was merged or deployed. If a merged fix was later reverted, the branch may still have no changes since the merge base. Check the history before dropping work.

## Homebrew on macOS

This third-party tap lives in this repository. [Review the formula](Formula/goose-owner.rb) first. It installs `git-receipt`, the demo and the setup helper, not Goose, a provider, a schedule or an Owner profile.

```bash
brew tap oleg-koval/goose-owner https://github.com/oleg-koval/goose-owner.git
brew install oleg-koval/goose-owner/goose-owner
goose-owner-demo
```

For an optional fresh installation, install stock Goose CLI first. Review `$(brew --prefix goose-owner)/libexec`, then run `goose-owner-setup --check`. Run `goose-owner-setup` only when ready to create a new profile. Follow the PATH and provider steps [below](#install-in-a-new-profile). Homebrew upgrades and uninstalls affect only the packaged helpers. The [profile upgrade tool](UPGRADE.md) is in this checkout, not the original v0.1.0 ZIP.

## Verify the download

Download **both** `goose-owner-0.6.0.zip` and `goose-owner-0.6.0.zip.sha256` from [v0.6.0](https://github.com/oleg-koval/goose-owner/releases/tag/v0.6.0), not GitHub’s automatic source archives. In the folder containing both files, run:

```bash
shasum -a 256 -c goose-owner-0.6.0.zip.sha256 && unzip goose-owner-0.6.0.zip
```

On Linux, use `sha256sum -c goose-owner-0.6.0.zip.sha256` before extracting. Expect `goose-owner-0.6.0.zip: OK`. Stop on any mismatch. This checks file integrity, not the identity of the publisher. Open the extracted `goose-owner-0.6.0` folder for the demo.

## Try the demo

From the unpacked release folder on macOS, with Python 3 and Git:

```bash
/usr/bin/python3 tools/demo.py
```

No installation, API key or model call. The demo creates temporary Git repositories, checks a file, changes it, and reads the same receipt again. Or open [the interactive walkthrough](https://oleg-koval.github.io/goose-owner/) or the local `docs/index.html` in a browser.

| Before the edit | After the edit |
| --- | --- |
| [![Receipt for search-api: current true](docs/assets/current.png)](docs/assets/current.png) | [![Same task after a file changes: current false, exit 1](docs/assets/stale.png)](docs/assets/stale.png) |

`DELIVERED` records what happened. **`current` tells you whether the evidence still matches.** After the edit, `receipt` exits 1. That means the previous pass is stale, not that a new test failed. The receipt command never reruns checks.

Run `/usr/bin/python3 tools/demo.py --explain` to inspect the edit in isolation. For an installed profile, use `goose-owner-task receipt TASK_ID --explain`. See [what the fingerprint covers](control/README.md#reading-a-receipt).

## Pick up where you left off

`/morning` brings stale checks and blockers to the top. In this example, the parser is ready for review, the release is blocked, and two tasks still have current evidence.

![Morning report for five demo tasks, with stale search-api and blocked release listed first](docs/assets/morning.png)

*Screenshots show CLI output from temporary fixtures in a styled terminal. JSON is indented for readability. [Reproduce the captures](docs/LAUNCH.md#regenerate-the-visuals).*

Use `/resume` to recover a handoff, `/queue` to coordinate independent work, and `/improve` to review retry patterns. Overnight work is optional and requires separate approval. No engine fork is required for the basic profile.

**macOS first.** Not an official Goose distribution. This bundle contains settings **and executable tools**: copying just `settings.json` into Goose is not an installation. No credentials, models, personal task history or third-party skills are included.

## Install in a new profile

Use a trusted checkout. Review `settings.json`, `install.py`, `goose-owner`, the recipes and the hooks before running them. Tested with the stock Goose CLI 1.64.0, Git, Bash and macOS `/usr/bin/python3` 3.9.6. Goose must already be on PATH. The verification suite uses the macOS sandbox and local fake workers.

```bash
/usr/bin/python3 install.py --check   # check source layout only
./verify                             # isolated test install, not your actual profile
/usr/bin/python3 install.py           # fresh install only
export PATH="$HOME/.local/bin:$PATH"
goose-owner configure                # choose and authenticate your own provider
# In a trusted Git project:
goose-owner session
```

The installer creates `~/.local/share/goose-owner/` and three links under `~/.local/bin`: `goose-owner`, `goose-owner-task`, `goose-owner-insights`. It refuses an existing install, state directory or conflicting link. It never imports or links your usual Goose configuration or authentication. The launcher sets a separate Goose path root; inherited environment credentials, system keychains and available external tools are not isolated by that setting. Check provider terms and cost before starting a session. No scheduler is installed automatically.

## Example workflows

| Situation | Try this in an Owner session | What to inspect |
| --- | --- | --- |
| Fix a regression | `/fix Reproduce the empty-title bug with a failing test. Fix it locally. No workers or publishing.` | Compare the failure and the passing rerun. Use `/finish` to check the latest tree. |
| Hand off work | Save a [checkpoint](control/README.md) with a nonsecret goal, done and next. In a later session use `/resume TASK_ID`. | Confirm the worktree and branch before continuing. Notes are not authorization. |
| Plan two tasks | `/queue Plan a parser fix and a docs correction. Lead only; no workers.` | Review dependencies and use separate worktrees before authorizing parallel work. |
| Review yesterday | `/morning` then `/review Inspect the stale task and explain the diff. Do not publish.` | Distinguish stale evidence from a failing check. Review overnight candidates manually. |

## A normal day

Start with `/morning`. Ask for an outcome, scope, verification and explicit boundaries. For example:

```text
/fix Reproduce the empty-title bug. Add a regression test, fix it, and show the evidence. Keep changes local. No delegation or publication.
```

For several objectives, try `/queue Add input validation and document the new behavior. Keep the work local.` A lead can work without launching extra workers. Only authorize independent workers for separate trusted worktrees. Save a nonsecret checkpoint before pausing and use `/resume TASK_ID` in the next session. Finish with `/review` and `/finish`. Check the final receipt rather than relying on a chat summary.

| Commands | Purpose |
| --- | --- |
| `/morning`, `/overnight` | Review status and plan, not authorization |
| `/build`, `/fix`, `/queue`, `/resume` | Implement, coordinate and resume |
| `/research`, `/audit`, `/review`, `/polish` | Investigate, inspect and refine |
| `/finish`, `/ship`, `/contribute` | Verify delivery and prepare gated actions |
| `/retro`, `/improve` | Record a project lesson or review patterns |

See [the controller guide](control/README.md) for exact arguments, check declarations, receipts, retry limits, interrupted tasks and approvals. A local pass is not proof of deployment. Use `goose-owner-task morning`, `goose-owner-task night status` and `goose-owner-insights --learn` without opening a chat.

## What to customize

- `settings.json`: profile defaults, commands, role selection and hook switch. The installer generates absolute paths for each user. Developer tools and Smart Approve are enabled; no provider is preselected. Use a stricter mode in Goose if needed. Do not store credentials here.
- `workflows/`: persistent guidance, hints, 15 recipes and six role descriptions (lead, builder, critic, QA, scout and release). Role files describe duties, not autonomous processes. Tool and role discovery depend on the installed Goose version and extensions.
- `control/`, `insights.py`: Git receipts, task memory, queue, night runner and feedback. `/improve` is read-only. Six fixed preferences start inactive. Two explicit corrections for distinct tasks unlock a preview, not automatic activation. Review the rendered change before approval. One-step rollback is supported.
- `bridge/`: [metadata hooks and best-effort guard](bridge/README.md). Set `hooks` to false before installation to omit this plugin and the briefing helpers. Agterm support is optional.
- `optional/herdr.json`: example fragments only. Merge `programs` into Herdr's programs configuration and `global` into its keys configuration at the managed source. Do not replace whole files. The installer does not change Herdr, a dashboard, remote services or dotfiles.
- `optional/skills.patch`: optional global skill filtering for an independently built Goose at revision `d7dcf763dfddd8e2fe123320fcee593c555406e6`. The launcher contains the core, Go, web, cloud, product and media name lists. Stock Goose does not implement this filter. No skills are installed or fetched. `GOOSE_OWNER_BIN` can select an absolute path to a separately reviewed binary. Filtering is not access control.

## Optional macOS automation

With hooks installed, inspect `schedule`, `disable-schedule`, `bridge/generate_launchd.py` and `control/night.py`. Only then run `./schedule` if you want all three user LaunchAgents: text summaries at 08:00 and 23:00 and a 01:00 local check for a separately approved one-night plan. Remain logged in. Use `./disable-schedule` to retire matching jobs. Separately cancel pending approvals with `goose-owner-task night cancel`. Disabling the schedule is not cancellation.

Foreground Codex delegation and overnight candidates require a compatible CLI at `~/.local/bin/codex` and a ChatGPT login. They are optional. The night runner permits one to three approved ready tasks, sequentially, with a 900-second scheduling budget, 240-second workers and 90-second test presets. Setup and cleanup add overhead; there is no hard token cap. Supported tests: `python3 -B -m unittest discover` and `node --test` with a compatible Node binary on the restricted PATH. Worker access to model services can send project content outside the machine. Only approve trusted projects and nonsecret goals. Inspect candidates manually before any integration.

## Maintenance

Run `./verify` on macOS and `ruff check --target-version py39 .` before proposing changes. The test suite includes intentional failing child commands; look for the suite and integration exit status. Test fixtures never need real model calls. The verification script prints its temporary home for inspection. Keep runtime files outside the source tree. For a matching public profile, use the [opt-in upgrade and rollback guide](UPGRADE.md). No automatic updates or state migrations. To retire the profile, cancel pending plans, disable its schedule, check for active workers, then remove only matching launcher links and archive the Owner profile and private state separately. Stock Goose remains available.

See [security and distribution notes](SECURITY.md) before sharing.

## Contributing

[Report a bug or suggest a workflow](https://github.com/oleg-koval/goose-owner/issues/new/choose) or follow the [contribution guide](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities [privately](SECURITY.md).

Created by [Oleg Koval](https://github.com/oleg-koval). This is an independent profile, not an official Goose distribution.

## License

[Apache-2.0](LICENSE). The optional patch includes [Goose](https://github.com/aaif-goose/goose) source context under [Apache-2.0](optional/APACHE-2.0.txt) and adds the `OWNER_SKILL_NAMES` filter. No upstream executable is bundled.
