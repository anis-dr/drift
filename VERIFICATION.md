# Drift 1.8 verification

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
All nine suites require `.Proved` for exact graph exploration and for conformance
against every reachable edge. They run without depth or state budgets,
symmetry folding or random sampling. The tests also assert the graph sizes.
A bounded, sampled or unknown result fails the proof gate.

| Finite model | Reachable states | Edges | Exploration | Conformance |
| --- | ---: | ---: | --- | --- |
| [Cleanup consent and eligibility](proofs/cleanup_tests.blood) | 1,025 | 1,024 | Proved | Proved |
| [Recovery and crash graph](proofs/recovery_tests.blood) | 392 | 7,840 | Proved | Proved |
| [Recovery, selection, retention and identity inputs](proofs/recovery_tests.blood) | 1,409 | 1,408 | Proved | Proved |
| [Protection](proofs/protection_tests.blood) | 49 | 48 | Proved | Proved |
| [Accounting](proofs/accounting_tests.blood) | 385 | 384 | Proved | Proved |
| [Selection](proofs/selection_tests.blood) | 6 | 24 | Proved | Proved |
| [Mixed mute window](proofs/alerts_tests.blood) | 49 | 90 | Proved | Proved |
| [Notification thresholds](proofs/alerts_tests.blood) | 25 | 24 | Proved | Proved |
| [Retention](proofs/retention_tests.blood) | 513 | 512 | Proved | Proved |
| [Daemon lifecycle](proofs/daemon_tests.blood) | 7 | 63 | Proved | Proved |
| [Forecasts](proofs/forecast_tests.blood) | 897 | 896 | Proved | Proved |

Recovery and alerts each have two graphs. The crash, mixed mute, selection
and daemon graphs follow state transitions. The other seven graphs use
[a shared harness](proofs/cases_tests.blood) with one initial state and one
edge per finite input or complete trace. Each terminal state includes the
input index and observed result. Each domain has separate specification
and production adapter functions. Graph sizes refer only to these domains.
No claim extends to arbitrary filesystems, input sizes or OS behavior.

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
and [undo](src/cleanup/recovery.blood) via the [batch runner](src/cleanup/batch.blood). The two sides share only journal and
environment events. They compute move and restore outcomes independently.
The model exercises changed and protected targets, missing entries,
stale records, wrong batch IDs and occupied destinations. For every
reachable state with the first newer item missing, the second blocked by
a replacement and the older one available, explicitly selecting and
confirming the older batch restores it and leaves both newer items alone.

The negative control bypasses move consent. Blood returns `.Violated`
with the checked counterexample `SelectMove → Confirm → Intent → Crash → Move`.
The final move must be refused because the crash cleared consent.

The cleanup inputs vary a malformed reply, terminal presence, plan stamp,
protected path, risk, completeness, external detector, cache tag, duplicate
selection and changed Trash identity. The recovery table crosses five
journal states with four batch requests, sixteen combinations of protection,
occupancy, missing Trash entry and record replacement, and four whole-batch
capacity cases at a three-row limit. This includes interruption before or
after either rename. A successful restore leaves the recoverable states.
Another 128 inputs vary device and inode matches on all three objects and
the final directory type. Both rename paths use this identity decision.
The protection suite varies six component relationships, a resolved alias,
device and inode. It assumes macOS supplied the correct observations.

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
[record_growth](src/analysis/window.blood). The independent model checks
the overall net and peak, unmuted net and peak, alert bit and preserved
positive trigger. This finite result excludes arbitrary directory counts,
notification delivery and missing filesystem events. Other tests exercise
later mute changes, crowded contributor lists and negative overall growth.

The cooldown table crosses notifications on and off, three growth amounts
around 100 MiB and four timestamps covering clock reversal, just before,
at and just after one hour. It checks both the decision and saved timestamp.

### Accounting, selection and history

The accounting proof visits all 24 permutations and 16 subsets of four
files on one device. Two names share an inode, a second inode shares the
same full data fork and a third has unknown sharing. Residual blocks stay
independent. The oracle counts distinct inodes and forks directly. The
adapter checks the listing, selected subset and filtered downloads.
Observations are valid, stable and fit signed 64-bit totals. The proof
cannot infer partial block overlap or recoverable space. Real APFS tests
exercise clones, sparse hard links, drill-down, cache checks and the TUI.

Selection explores every reachable marking of a parent, child and prefix
neighbor, plus toggles of an incomplete entry. Retention checks all four-row
traces assigning each chronological measurement or gap to one of two roots.
Each query keeps the newest two entries and reports eviction. Production
uses 1,024 entries with the same trim operation for its 64 MiB byte cap.
Filesystem tests check isolated journals and reject a mismatched root.

The daemon transition table covers startup, baseline, first sample, dropped
events, complete and partial measurements, stop, failure and restart. The
worker publishes readiness only after the first capacity attempt. Real
launchd, event timing and crash durability require integration tests.
The forecast domain checks every seven-day sequence of flat days or
100-byte losses in seven variants. Those include valid data, short history,
changed capacity, time disorder, invalid available space, a gap over
48 hours and invalid current use. At least five declining days are needed
to project in this domain. Real trends can change after measurement.

## Runtime contracts

Blood 0.0.19 checks `requires` and `ensures` at runtime. Run the disposable
[contract probe](tests/contracts.py) with `python3 tests/contracts.py`. It
builds an isolated package with a nonnegative argument requirement and a
positive result guarantee. Passing −1 triggers `requires_violation`.
Returning zero triggers `ensures_violation`. Both development and release
executables exited 101 for each violation and both native test modes
reported failure with exit 1. These eight checks exercise actual enforcement.

Production preconditions constrain internal inputs such as nonempty median
samples, positive retention bounds and nonnegative stream charges.
Postconditions check consent, eligibility and identity on successful moves,
restore membership and outcomes, journal bounds, stream deductions, cooldown
and the minimum evidence for a projection. Missing consent, protected items,
stale plans and inconsistent readings remain normal inputs. Explicit checks
handle them. Contracts check executed paths and successful returns. They
cannot validate external observations or establish behavior on unexecuted
paths. Keep the independent finite models and integration tests.

## Local 1.8 verification

The pinned compiler passed `blood check` and reported zero lint findings.
All 29 native tests, including the nine suites, passed in development and
release modes. The macOS integration run passed all 72 tests. Disposable
fixtures covered replacement of Trash during confirmation, interruption
on either side of a restore rename, an isolated corrupt root journal and
the logical size of a marked sparse hard link after cache reload.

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

For 1.8, `python3 tests/benchmark.py` measured medians of 0.281 s for scan,
0.256 s for usage JSON and 0.319 s for discovery over 12,020 files.
`python3 tests/stress.py --files 50000 --churn-seconds 10` measured
0.113 s and 7.4 MiB peak RSS for usage JSON, then 0.141 s and 7.5 MiB
after adding 4,096 clones. The interactive first view took 0.186 s and
quit took 0.008 s with 14.2 MiB peak RSS. The disposable worker handled
7,550 writes in ten seconds in six batches without a full rescan. These
are local observations.

The following 1.7 baseline was recorded on Apple silicon with temporary APFS fixtures. These are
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
The current macOS tests fill two temporary per-root journals and verify
that eviction in one leaves the other untouched. A held capacity lock
verifies that readiness follows the first sample attempt.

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
