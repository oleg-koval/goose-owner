# goose-owner-task

Local persistent receipts for Goose owner workflows. Python 3 standard library
only. Set `GOOSE_OWNER_STATE` to use an isolated state directory; it is created
with mode 0700. Install or symlink `control.py` as `goose-owner-task` on PATH.

```sh
goose-owner-task admit TASK_ID PROJECT --cwd /absolute/worktree
goose-owner-task phase TASK_ID PLANNING
goose-owner-task phase TASK_ID IMPLEMENTING
goose-owner-task declare TASK_ID unit -- python3 -m unittest
goose-owner-task declare TASK_ID lint -- ruff check .
goose-owner-task phase TASK_ID VERIFYING
goose-owner-task check TASK_ID unit -- python3 -m unittest
goose-owner-task check TASK_ID lint -- ruff check .
goose-owner-task phase TASK_ID DELIVERED
goose-owner-task status TASK_ID
goose-owner-task phase TASK_ID BLOCKED --reason 'waiting on access'
goose-owner-task resume TASK_ID
```

A check must be declared before it can run, and must be run in VERIFYING with
the same argv supplied after `--`; repeat the declared argv verbatim for each
check run. Only a SHA-256 digest of the argv is stored;
raw arguments and output are discarded. Each declared check gets up to three
failed attempts per tree; successful checks do not consume retries. Checks
have a 300 second limit and run without the database lock. A separate
nonblocking per-task lock prevents a second check or phase change until the
check process exits. Failed checks, including timeouts and missing programs,
return nonzero. `status` only reports current evidence and never changes state;
`resume` is the only command that leaves BLOCKED and requires an existing
checkout. Delivery
requires every declared check to pass against the same current Git tree.
Fingerprints include HEAD, staged and unstaged changes, and untracked paths
(including names containing newlines). Symlinks are not followed; their link
targets are fingerprinted. A missing checkout makes `status` report invalid
evidence; `resume` fails until the checkout exists.

```sh
GOOSE_OWNER_STATE="$(mktemp -d)" python3 -m unittest -v
```

## Short path for engineering work

`goose-owner-task start TASK_ID PROJECT --cwd /absolute/worktree` replaces the first two commands above. Choose nonsecret IDs and check names. Declare the planned checks in PLANNING before entering IMPLEMENTING. Inspect changes and test coverage yourself before VERIFYING. Check failures distinguish `timeout`, `launch_error`, `nonzero_exit` and `tree_changed`. Diagnose before retrying. After delivery, `goose-owner-task receipt TASK_ID` emits a compact JSON summary and returns nonzero for unfinished, stale or missing evidence. It does not re-run commands or verify external deployments.

### Reading a receipt

`goose-owner-task receipt TASK_ID --explain` (or `--verbose`) adds a reason and per-check evidence to the compact JSON. Exit 0 requires a delivered task with at least one check and all checks current. A check can pass before the task is delivered. A queue task on the wrong branch reports `branch_mismatch`, even at the same commit.

Compare `recorded` at check start with `live` at inspection. `head_tree` is Git’s `HEAD^{tree}` object ID. It covers committed files only. The SHA-256 `fingerprint` also accounts for local edits. `changed` lists the inputs that differ: `head` (commit), `tracked` (working files compared with HEAD), `index` (staged diff against HEAD), and `untracked` (nonignored names and file contents or symlink targets). Staging an edit can affect both `tracked` and `index`. The explanation omits paths, command arguments and output. Older receipts can still match by fingerprint. Missing historical tree IDs and component comparisons are `null`.

Use `goose-owner-task receipt TASK_ID --files` privately to add `files.total` and up to ten changed paths per check. Set `--limit 25` to see more. Each entry has a `path`, a `status` (`A`, `M`, or `D`) and `scope: all`. New checks save dirty paths and hashes locally. Older checks or missing Git history can return `files: null`. The list does not affect the verdict. Omit `--files` before sharing a receipt.

A receipt compares local snapshots, not every byte a command could read. Ignored files, external dependencies and changes made and reverted between snapshots can escape detection. Git settings can affect diffs. Avoid concurrent edits. Receipts are local records, not signed attestations.

`goose-owner-insights --week` also summarizes seven days of local user-session usage and retained hook failure categories. No session contents, prompts or raw tool calls are read from the database. Usage totals are cumulative, not quota or cost; cache reads are separate. Hook events are not a failure rate.

## Cross-session handoff

Keep one short note per open Git task. At a milestone or before pausing, send
exactly three nonempty strings (up to 1,200 characters each, 8,192 total input)
on stdin. Use only nonsecret summaries. Do not copy prompts, commands, logs or credentials.

```sh
goose-owner-task checkpoint TASK_ID <<'NOTE'
{"goal":"Keep shortcut across sync","done":"Added installer test","next":"Run clean install fixture"}
NOTE
goose-owner-task recall                 # one open task in this worktree
goose-owner-task recall TASK_ID         # explicit lookup from another folder
goose-owner-task forget TASK_ID         # remove note only, not task or checks
```

Notes replace the previous note in the private local tasks.json file. They are
not encrypted. Recall returns the goal, progress, next step, task state, blocker,
deferred questions, current check flags and Git comparison. It does not execute
notes or change task state. `changed`, `missing` and `no_checkpoint` require
inspection. Ignored files and remote state are outside the comparison. A zero
exit code means a record was found, not that it is safe to resume. No match or
multiple matches returns nonzero with candidate IDs. Delivered tasks require
an explicit lookup and must never be reopened. A blocked task stays blocked.

## Active-session queue

Use `/queue Fix the CLI parser, then update its examples` or `/queue status demo-42`.
The Owner lead drives the loop, not a daemon. Only use trusted worktrees. Never
include secrets, raw prompts or shell commands in objectives. Choose unique task
and batch slugs. `goose-owner-task morning` lists task IDs, and `status ID`
shows its queue metadata. All commands below run in the current user account.

```sh
t=goose-owner-task
printf '%s\n' 'Handle blank titles' | $t enqueue titles demo --batch demo-42 --priority 1 --cwd /trusted/app
$t declare titles unit -- npm test
printf '%s\n' 'Check title examples' | $t enqueue examples docs --batch demo-42 --after titles --cwd /trusted/docs
$t declare examples docs -- npm test
$t report demo-42
$t take titles
# Implement and review the diff in /trusted/app.
$t phase titles VERIFYING
$t check titles unit -- npm test
$t phase titles DELIVERED
$t receipt titles
$t report demo-42
```

Priority 1 is highest, 2 default, 3 lowest. Ties use insertion order. Repeat
`--after ID` for existing predecessors in the same batch. They must have current
receipts at assignment. `report` lists the next safe wave, not all unfinished
work. At most three active queue reservations across batches, one per overlapping
checkout. It cannot police unrelated processes. Combine edits to one worktree
when possible. `complete` requires all receipts to be current at report time.

Only with explicit authorization for the selected goals, inspect `recall ID`
and dispatch instead of taking the work yourself:

```sh
goose-owner-task dispatch demo-42 --execute titles
```

Select one to three ready IDs. Each sends its current checkpoint goal to an
ephemeral ChatGPT-authenticated Codex worker using the local CLI, workspace-write
sandbox and a 240-second deadline. This uses subscription capacity. No background
queue, paid fallback, automatic approval or automatic publication. A successful
exit enters VERIFYING, not DELIVERED. Inspect the worktree yourself. Worker output
is discarded. Use `phase ID IMPLEMENTING` if corrections are required, then verify.

On interruption inspect `report BATCH`, `recall ID`, `status ID`, the actual diff
and any remaining processes. If blocked, record `phase ID BLOCKED --reason ...`.
Only after confirming scope and resolving the blocker, `requeue ID` explicitly
accepts the current tree on the recorded branch, clears prior check successes,
and returns an unfinished item to planning. Refresh the checkpoint goal to spell
out remaining work before redispatch. Three assignments total per task. Never
retry blindly. Check commands are not stored: reconstruct from trusted project
instructions and verify the digest by using the same argv. If later changes made
a delivered queue receipt stale, review those changes and run `recheck ID NAME --
COMMAND ...` for each declared check; this never reopens implementation. Missing
or failed evidence is not delivery. A task checkpoint is history, not permission.

## One-night candidates

Foreground `/queue` never opts in. For one to three independent, ready tasks in trusted clean Git checkouts with nonsecret goals and no unresolved questions, declare only `python3 -B -m unittest discover` or `node --test` (exact argv). Check each selected task personally:

```
goose-owner-task night preview ID [ID ...]
goose-owner-task night approve TOKEN ID [ID ...]
goose-owner-task night status
goose-owner-task night cancel
```

Preview is read-only. Approve only the exact reviewed IDs in order, date, goal, branch, commit and checks. The token binds the ledger records and budget, not user identity. Cancel only while pending. The next local 01:00 is tomorrow if already 01:00 or later. LaunchAgent requires a logged-in session; a delayed start at or after 02:00 expires. `night run` is the scheduler entry point, not a way to bypass approval.

One sequential wave, 900 seconds of scheduling budget, one ChatGPT Codex invocation per task (240 seconds max), 90 seconds per independent preset. Setup and cleanup can add overhead. No API fallback or hard token cap. A quota error, timeout or worker/preflight error pauses remaining work; no automatic retry. A lost runner requires inspection, not replay.

Only tracked regular files from a Git archive (100 MB limit) are used. Avoid secrets and untrusted code: workspace-write is not a VM or full read isolation. Verification runs locally with writes and networking denied. Missing dependencies, unsupported paths or empty tests can prevent verification. Review `~/.local/state/goose-owner/night-DATE-*/ID` against the approved commit, including tests and new files. The private report.json contains outcomes, not transcripts. `verified_for_review` is not delivery. Reserved tasks stay BLOCKED. After inspection and approval, requeue, take, integrate selected edits manually and verify the source checkout for a current receipt. No automatic commit, push or publication.

## Morning engineering snapshot

`goose-owner-task morning` reads a ledger snapshot without holding the ledger lock during Git checks. It groups stale or unavailable receipts, blockers, recorded questions, per-batch queue readiness, work in progress and current receipts. It does not rerun checks, resolve questions, approve work or change tasks. A current receipt is local tree evidence, not proof of a live deployment. A changed or missing checkout is not proof of a failed deployment either.

New deliveries record a timestamp on the DELIVERED transition. Older receipts without that field remain undated; a retro or recheck is not a new delivery. Ready items are alternatives per batch, not a simultaneous assignment plan. Check `report BATCH` again before taking work. Use `receipt ID` or `status ID` privately for details. `/morning` and the scheduled 08:00 report add `night status` separately so an unavailable task snapshot need not hide overnight results. Reports exclude goal text, checkpoint contents, question text, raw blocker reasons and repository paths. Keep task and batch IDs nonsecret.

## Owner learning and rollback

`/improve` or `goose-owner-insights --learn` reads local evidence. It does not change policy. Seven-day usage is aggregate user-session activity, not quota. Hook counts are from two retained logs. Future checks keep the last 32 timestamped outcomes and same-tree retry flags per check in the task ledger. A retry means a check following failure on the same recorded tree, not necessarily a wasted run. History is not backfilled. Never infer the cost of a failure from usage totals.

The queue comparison is a snapshot of tasks with exactly one foreground assignment. It counts recorded deliveries, including ones whose evidence may now be stale, not live deployments. Timings require both new timestamps and include waiting and review. Mixed, repeated, unassigned and overnight work cannot establish which route was better. Compare similar tasks over time; do not infer causation from a ratio. Use `morning` for current receipts.

Fixed Owner-only preferences: `concise`, `batch-questions`, `focused-checks`, `tool-preflight`, `small-context`, `review-first`. These are advice, not executable rules or permissions. Record a correction only when explicitly requested for a specific existing task. Two distinct task IDs are required for a proposal; duplicate votes do not count.

```
goose-owner-insights --feedback TASK RULE
goose-owner-insights --preview RULE
goose-owner-insights --activate RULE TOKEN
goose-owner-insights --active
goose-owner-insights --rollback
goose-owner-insights --forget RULE
```

Preview and activation test the bounded rendering and preservation of existing preferences. Review the exact before/after before personally activating. The token binds that preview and preference revision; it is not authentication. Test the behavior on a representative task and compare retries or review quality. Rollback restores the preceding activation once. Forget removes that rule's feedback and activation, clearing the undo slot. Private learning.json holds fixed keys, hashed task identifiers (not anonymous), a revision and a previous selection. No free-text preferences, raw transcripts, automatic activation, shared skill edits or permission changes.
