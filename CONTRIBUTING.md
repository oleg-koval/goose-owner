# Contributing to Goose Owner

Start with the [local demo](README.md#try-the-demo). It needs Git and Python, not a provider account. For bugs, [open an issue](https://github.com/oleg-koval/goose-owner/issues/new/choose) with a disposable example. For vulnerabilities, follow [SECURITY.md](SECURITY.md) instead. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Pull requests

For features, new dependencies or refactors, open an issue and wait for maintainer agreement before coding. Bug fixes and documentation changes do not need prior agreement. Keep each pull request to one problem.

The Contributor governance check requires outside contributors to link a Goose Owner issue. Under `### Acceptance criteria` in the issue, list each observable result as a bullet. For example, for `- [ ] A changed file invalidates the receipt`, include this in the PR description, replacing the example number and result:

```markdown
Closes #123

#### Criterion: A changed file invalidates the receipt
Evidence: After editing the fixture, the gate exited nonzero and reported a stale receipt.
```

Repeat the heading and evidence for each bullet. Copy the text exactly, without the checkbox. Edit the PR description to rerun the check. The `needs-maintainer-review` label means a maintainer still needs to assess the evidence. The owner and trusted automation on matching repository branches are exempt.

Name any AI tools you used, review every line and explain commits attributed to someone else. Never send private task data to a model.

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

For the portable checks, use [Charter v0.2.54](https://github.com/oleg-koval/charter/releases/tag/v0.2.54), Python 3, Git and Node.js 24. Inspect `.charter/checks.toml` before running `charter doctor` and `charter check` from a trusted checkout. These checks cover standalone receipts and contributor governance, not the full macOS verification. To run just the governance tests, use `node --test tests/contributor-governance.test.mjs`.

## Maintainer release checks

Wait for Checks on the exact commit. From a clean checkout, review the changelog and run `tools/check-package` with a new version and an empty output directory, for example `tools/check-package 0.2.0 "$(mktemp -d)"`. Review the extracted contents and scan them and Git history with Gitleaks before publication. Tag only the tested commit and attach the generated ZIP and checksum together. Download both again and follow the [checksum instructions](README.md#verify-the-download) with the new version. Never replace published assets or move a release tag.
