# Drift 1.7 verification

## Required proof check

Run this command from the package root on Apple silicon macOS with Python 3,
Blood 0.0.19 and the Command Line Tools on PATH.

```bash
scripts/verify-proofs
```

The [check](scripts/verify-proofs) fetches locked dependencies and runs
the entire [proof directory](proofs) with Blood's native engine and
`BLOOD_NO_VERDICT_CACHE=1`. It accepts no filters. It checks the exact
set of test names, totals and individual completion records in Blood's
JSON. Missing, renamed, extra, skipped, refused, cached, incomplete or
failed cases fail the command. Register new proofs in `REQUIRED` alongside
their implementation. Normal `blood test` discovers these tests too, but
can reuse results.

Formal verification is mandatory for cleanup, purge, Trash and recovery
rule changes. Trace the rule through every caller and update the independent
model, conformance adapter and integration tests when changing a modeled
decision. If a new safety decision sits outside today's model, extend the
model and document the new assumptions. Keep the broken-consent control,
the mixed mute proof and explicit graph-size assertions. Explain every
change to the state space in review.

### Push and pull request checks

[GitHub Actions](.github/workflows/proofs.yml) runs the same command on
push and pull request events using a checksum-pinned Blood 0.0.19 release.
A failing check reports the problem after a push. It cannot prevent a direct
push or require a passing check for merge without repository rules.

To enable [the pre-push hook](.githooks/pre-push) in a new clone, inspect
`git config --show-origin --get core.hooksPath` and existing hooks first.
If you already use hooks, chain this hook from your existing pre-push
handler with the same ref input. Otherwise run once from the checkout.

```bash
git config --local core.hooksPath .githooks
```

This config applies to the clone and its linked worktrees. Each non-deletion
update to `refs/heads/main` checks a temporary Git archive of the outgoing
tip, even if HEAD or local edits differ. A missing tool, failed package
fetch or failed proof blocks that push. Git can bypass local hooks with
`--no-verify`, a different hooks path or a checkout without the hook.
Other clones need their own setup. Only the outgoing tip is verified. Neither runner can decide whether a human
modeled every relevant hazard. Review the model and adapter together.

## Exhaustive checks

The lockfile pins Blood's `pkg/verify` as a test-only dependency.
Both tests require `.Proved` for exact graph exploration and for conformance
against every reachable edge. They run without depth or state budgets,
symmetry folding or random sampling. The tests also assert the graph sizes.
A bounded, sampled or unknown result fails the proof gate.

| Finite model | Reachable states | Edges | Exploration | Conformance |
| --- | ---: | ---: | --- | --- |
| [Trash and undo](proofs/cleanup_tests.blood) | 392 | 7,840 | Proved | Proved |
| [Mixed mute window](proofs/alerts_tests.blood) | 49 | 90 | Proved | Proved |

### Trash and undo

The initial state has one older retained batch with one item in Trash.
The newer batch has one item in Trash and a second still at the source.
The model considers all orders of 20 actions including repeated attempts,
changing the selected batch, confirming, losing consent on interruption,
writing intent, moving, completing the journal, losing a Trash item,
creating a replacement and attempting restores. A pending rename can leave
the item at the source or in Trash. A blocked attempt is a self-loop.

The independent `expected_step` specifies which attempts can succeed.
The `adapter_step` implementation uses
[the production gates](src/cleanup/decisions.blood) called by
[clean](src/commands/cleanup.blood), [purge](src/cleanup/purge.blood)
and [undo](src/cleanup/undo.blood). The two sides share only journal and
environment events. They compute move and restore outcomes independently.
The model exercises changed and protected targets, missing entries,
stale records, wrong batch IDs and occupied destinations. For every
reachable state with the first newer item missing, the second blocked by
a replacement and the older one available, explicitly selecting and
confirming the older batch restores it and leaves both newer items alone.

The negative control bypasses move consent. Blood returns `.Violated`
with the checked counterexample `SelectMove → Confirm → Intent → Crash → Move`.
The final move must be refused because the crash cleared consent.

This is a finite policy result. Hazards are representative inputs to the
gates. The model assumes accurate eligibility, identity, protection,
confirmation and availability observations. It does not verify the CLI
parser, file inspection, arbitrary concurrent writers, lock semantics,
journal persistence, atomic rename, OS crashes or recovery from disk
failure. The integration suite uses actual disposable directories and
Trash, including a simulated interrupted journal, a conflict during
confirmation and a real partial restore. Those tests provide separate
evidence for the surrounding code.

### Mixed mute window

Each of two measurements in one window changes two directories, one muted
and one unmuted, independently by −100, 0 or +100 MiB. The adapter drives
[record_growth](src/analysis/growth.blood). The independent model checks
the overall net and peak, unmuted net and peak, alert bit and preserved
positive trigger. This finite result excludes arbitrary directory counts,
notification delivery and missing filesystem events. Other tests exercise
later mute changes, crowded contributor lists and negative overall growth.

## Scale and retention

Run each command separately. The stress harness creates disposable data on
the local volume, checks a free-space reserve and cleans up on exit. The
million-file run can be expensive even though most files are sparse.
The daemon portion requires a logged-in GUI session.

```bash
python3 tests/stress.py --files 1000000 --churn-seconds 0
python3 tests/stress.py --files 100000 --churn-seconds 30
blood test --engine native -k "simulated active days"
```

Observed locally on Apple silicon with temporary APFS fixtures. These are
individual wall-clock runs, including startup. Cache warmth differed between
runs. RSS is the peak resident memory of the measured process.

| Workload | Elapsed | Peak RSS |
| --- | ---: | ---: |
| One million sparse files, scan | 17.898 s | 7.3 MiB |
| Same tree, usage JSON | 16.907 s | 7.5 MiB |
| Same tree, discover JSON | 16.732 s | 10.3 MiB |
| Usage JSON after adding a 64 KiB source and 4,096 clones | 16.896 s | 7.4 MiB |
| Interactive usage, 100,000 sparse files plus source and 4,096 clones | 0.250 s to first usable view, 0.005 s to quit | 17.2 MiB |

The sparse files have 4 KiB logical lengths in alternating `node_modules`
and `.venv` trees. The harness checks logical totals and charges the cloned
data stream once. JSON retains only the top listing. The interactive run
uses a real pseudo-terminal, waits for the quit binding and sends `q`.
The full interactive tree was measured at 100,000 files only.

The disposable LaunchAgent handled 22,850 writes in 30 seconds across
50 folders, coalesced into 17 batches with zero full rescans. Its cumulative
CPU time stayed at 0.03 s over six idle seconds at the resolution of
`ps`, then reached 0.35 s. Sampled RSS went from 7,760 to 10,320 KiB.
The final index and stopped history both matched the expected total.
This short run cannot establish long-term CPU or memory behavior.

Eight **simulated** days exercise 768 active quarters plus eight baseline
markers, serializing and decoding the timeline across daily restarts.
A separate overflow test verifies eviction and the truncation marker.
The macOS tests also start and stop two temporary roots against one
legacy journal and check that each retains its own history. A held
capacity lock verifies that readiness follows the first sample attempt.
In a separate compatibility check the 1.7 binary read discovery history,
worktree snapshots, cached usage, mute and protection rules created by
the 1.6.1 executable. The fixture kept its file sizes and modification times.

## Independent skill evaluation

```bash
python3 tests/week_fixture.py
```

The command prints a temporary directory. Give a fresh evaluator only
its `evidence` subdirectory, including the question and sanitized CLI
reports. Keep the sibling `truth.txt` separate. The fixture simulates
dates and monitor windows and uses real sparse files. A fresh evaluator
using the updated skill identified all three growth offsets, interpreted
the ambiguous 1.6 activity label correctly, avoided double counting,
reported coverage and attribution limits, distinguished sparse logical
size from allocation and explained why cleanup was blocked. This single
scenario does not establish general accuracy.
