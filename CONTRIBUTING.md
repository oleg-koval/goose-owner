# Contributing to Goose Owner

Start with the [local demo](README.md#try-the-demo). It needs Git and Python, not a provider account. For bugs, [open an issue](https://github.com/oleg-koval/goose-owner/issues/new/choose) with a disposable example. For vulnerabilities, follow [SECURITY.md](SECURITY.md) instead. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Make a change

Fork the repository, branch from `main` and keep the change focused. For a behavior change, add a regression test in `control/` or `bridge/` and update the relevant guide. Use stand-ins, not live model calls. Never commit personal settings, session output, private paths or task state.

On macOS, use stock Goose CLI 1.64.0 on PATH, Git, `/usr/bin/python3` and [uv](https://docs.astral.sh/uv/). Review the checkout before running its scripts. A temporary HOME is not a security sandbox.

```bash
uvx ruff@0.17.6 check --isolated --target-version py39 .
uvx ruff@0.17.6 format --isolated --check --target-version py39 .
/usr/bin/python3 tools/demo.py
./verify
```

`./verify` installs into a disposable home, checks for accidental imports and duplicate installs, validates recipes and runs unit and integration tests. Some child commands deliberately fail. Check the final exit code. You do not need to configure a provider or enable scheduled jobs.

For walkthrough changes, [reproduce the screenshots](docs/LAUNCH.md) and check all three views and the local demo link at mobile and desktop widths. In your pull request, describe the outcome, evidence and any untested cases.

## Maintainer release checks

Wait for Checks on the exact commit. From a clean checkout, review the changelog and run `tools/check-package` with a new version and an empty output directory, for example `tools/check-package 0.2.0 "$(mktemp -d)"`. Review the extracted contents and scan them and Git history with Gitleaks before publication. Tag only the tested commit and attach the generated ZIP and checksum together. Download both again and follow the [checksum instructions](README.md#verify-the-download) with the new version. Never replace published assets or move a release tag.
