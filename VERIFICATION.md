# Drift 3.0 verification

## Milestone checklist

| Version | Implemented | Evidence |
| --- | --- | --- |
| 1.9 | Separate detectors and policy, saved locations, combined accounting | [Locations](proofs/locations_tests.blood), [conflicts](proofs/isolation_tests.blood) |
| 2.0 | Guided start, general scans, cleanup guide, Settings, activity | [Terminal and CLI fixtures](tests/test_everyday.py) |
| 2.1 | Installer inspection, downloads, caches and activity-aware groups | [File coverage](tests/native/catalog_tests.blood), [review](tests/test_review.py) |
| 2.2 | App ownership, versions and uninstall plans | [Application fixtures](tests/test_apps.py) |
| 2.3 | Treemap, file filters and external roots | [Exploration](tests/test_everyday.py), [allocation](tests/test_clones.py) |
| 2.4 | Opt-in verified duplicate review | [Data forks and sparse sets](tests/test_duplicates.py) |
| 2.5 | Media, backups, cloud uncertainty and restricted contents | [Personal data](proofs/personal_tests.blood) |
| 2.6 | Multiple monitors, growth windows and post-cleanup observations | [Monitoring](tests/test_daemon.py), [recreation and coverage](tests/test_review.py) |
| 2.7 | Installer metadata and explicit permanent actions | [Package, archive and UDIF fixtures](tests/test_permanent.py) |
| 2.8 | Caches, logs, temporary files and project artifacts | [Late arrivals, interruptions and live protection](tests/test_permanent.py) |
| 2.9 | Remove Local Download | [Isolated provider bridge and grouped terminal](tests/test_provider.py) |
| 2.10 | Personal files and duplicate keepers | [Keeper metadata](tests/native/keeper_tests.blood) |
| 2.11 | User apps and separate disposable caches | [Ownership fixtures](tests/native/removal_tests.blood) |
| 3.0 | Shared selection, action and volume review | [Real terminals and mixed locations](tests/test_permanent.py) |

These are implementation milestones on main. There are no release tags
for this sequence. The coverage examples are representative. In particular,
external mount ordering uses modeled devices, and cloud fixtures exercise
paths and supplied placeholder evidence without contacting a live provider.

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

Formal verification is mandatory for cleanup, purge, provider and activity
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
The gate runs 34 named checks. All positive models require `.Proved` for exact graph exploration and for conformance
against every reachable edge. They run without depth or state budgets,
symmetry folding or random sampling. The tests also assert the graph sizes.
A bounded, sampled or unknown result fails the proof gate.

| Finite model | Reachable states | Edges | Exploration | Conformance |
| --- | ---: | ---: | --- | --- |
| [Cleanup consent and eligibility](proofs/cleanup_tests.blood) | 1,025 | 1,024 | Proved | Proved |
| [Permanent journal and crashes](proofs/permanent_tests.blood) | 12 | 96 | Proved | Proved |
| [Scope, prefix outcomes and space observations](proofs/permanent_tests.blood) | 6,145 | 6,144 | Proved | Proved |
| [Action, volume and keeper isolation](proofs/group_consent_tests.blood) | 129 | 128 | Proved | Proved |
| [Duplicate pair validation](proofs/keeper_tests.blood) | 32,257 | 32,256 | Proved | Proved |
| [Provider evidence](proofs/provider_tests.blood) | 2,049 | 2,048 | Proved | Proved |
| [Exclusive app ownership](proofs/app_removal_tests.blood) | 1,537 | 1,536 | Proved | Proved |
| [Protection](proofs/protection_tests.blood) | 49 | 48 | Proved | Proved |
| [Parallel charges](proofs/traversal_tests.blood) | 129 | 128 | Proved | Proved |
| [Index invalidation](proofs/traversal_tests.blood) | 257 | 256 | Proved | Proved |
| [Fresh equivalence](proofs/traversal_tests.blood) | 1,025 | 1,024 | Proved | Proved |
| [Directory joins](proofs/accounting_tests.blood) | 65 | 64 | Proved | Proved |
| [Progressive allocation](proofs/accounting_tests.blood) | 97 | 96 | Proved | Proved |
| [Accounting](proofs/accounting_tests.blood) | 385 | 384 | Proved | Proved |
| [Selection](proofs/selection_tests.blood) | 6 | 24 | Proved | Proved |
| [Mixed mute window](proofs/alerts_tests.blood) | 49 | 90 | Proved | Proved |
| [Notification thresholds](proofs/alerts_tests.blood) | 25 | 24 | Proved | Proved |
| [Retention](proofs/retention_tests.blood) | 513 | 512 | Proved | Proved |
| [Daemon lifecycle](proofs/daemon_tests.blood) | 7 | 63 | Proved | Proved |
| [Forecasts](proofs/forecast_tests.blood) | 897 | 896 | Proved | Proved |
| [Saved locations](proofs/locations_tests.blood) | 33 | 32 | Proved | Proved |
| [Storage estimates, legacy measurements and shared identities](proofs/allocation_tests.blood) | 65 | 64 | Proved | Proved |
| [Folder attribution and Git evidence](proofs/attribution_tests.blood) | 129 | 128 | Proved | Proved |
| [Detector isolation and content restrictions](proofs/isolation_tests.blood) | 129 | 128 | Proved | Proved |
| [Personal data and locality](proofs/personal_tests.blood) | 65 | 64 | Proved | Proved |
| [Quiet selection and cloud paths](proofs/review_tests.blood) | 97 | 96 | Proved | Proved |
| [Independent duplicate keeper](proofs/duplicates_tests.blood) | 2,198 | 2,197 | Proved | Proved |
| [Locked approval inputs](proofs/authority_tests.blood) | 129 | 128 | Proved | Proved |
| [Competing reviews](proofs/interleavings_tests.blood) | 120 | 1,560 | Proved | Proved |
| [Cleanup observations](proofs/effects_tests.blood) | 81 | 80 | Proved | Proved |
| [App absence evidence](proofs/leftovers_tests.blood) | 97 | 96 | Proved | Proved |
| [Incremental index](proofs/index_tests.blood) | 148 | 2,960 | Proved | Proved |

Some named checks cover two graphs. Negative controls deliberately
break consent, stale review handling, keeper, provider, app or monitor decisions. Most input tables use
[a shared harness](proofs/cases_tests.blood) with one initial state and one
edge per finite input or complete trace. Each terminal state includes the
input index and observed result. Each domain has separate specification
and production adapter functions. Graph sizes refer only to these domains.
No claim extends to arbitrary filesystems, input sizes or OS behavior.

### Scope, evidence and authorization

- Two selected locations vary by order, device, inode and four path
  relationships. The most recently selected identity replaces a stale
  identity at the same path. A different device underneath a selected
  location remains separately measurable. The graph assumes canonical
  paths and supplied identities. The CLI checks live directories and
  excludes missing or changed ones. Combined measurements also check
  single-link file identities for firmlink overlap.
- The Storage model varies missing baseline allocation, gaps at either
  endpoint, sparse versus populated files, a shared identity between
  roots and the selected metric. It checks ranking, displayed sizes,
  matching units for deltas and both combined totals. It assumes correct
  stat data and file identities. [Storage fixtures](tests/test_allocation.py)
  cover a sparse virtual disk, partial scans, nested findings, hard links,
  preview selection and old journals. Unlike Explore, Storage has no clone
  stream evidence. Shared physical extents can appear multiple times.
- Folder attribution crosses verified Git metadata, the linked flag, a
  misleading path, classification, a custom file rule, a grouped ancestor
  and a previously charged link. It checks the production rule and folder
  collector against independent labels and totals. The model assumes the
  metadata adapter and incoming byte charges are accurate. [Filesystem
  tests](tests/test_comparison.py) use real Git checkouts, a copied marker,
  unrelated folders, nested custom stores, stale history and terminal views.
- Isolation crosses built-in protection, two custom matches, protected
  ancestors and descendants, placeholder state and cloud context. A
  detector cannot grant permission. The group review graph crosses
  activity, live eligibility, six timestamps and four path contexts.
  The personal-data domain crosses 16 example paths with all four
  combinations of provider and dataless flags. It checks the content
  guard, protected ancestors and consistency with catalog locality.
  The model assumes macOS metadata and directory observations are correct.
- Each of three equal-content inode slots has twelve combinations of
  link count, clone evidence and uncertainty, plus a missing observation.
  All 2,197 inputs reach the actual review planner. The broken adapter
  loses a keeper on the first input. Byte comparison, concurrent edits,
  unreadable data and clone lookup depend on the filesystem tests.
- The approval table crosses seven independent changes to evidence or
  confirmation. The competing-review graph explores two clients reviewing
  one artifact. Each can open, confirm or execute, or crash after intent
  or after removal. Protection changes, replacement scans and restart can
  intervene. The adapter uses production consent, current-review, preview
  equality and action gates. A deliberate stale-approval bug fails after
  four events. Only the last transfer phase is represented. The model
  assumes the inventory lock serializes replacement scans, the batch
  lock serializes journal writers and the protection lock serializes
  rule edits with each item. It assumes atomic, durable journal replacement
  and exclusive rename. It does not prove those OS primitives or exclude
  uncooperative writers. The journal graph below covers interruptions.
- The observation table crosses five journal states with stable evidence,
  complete coverage, an observed missing name and a different identity.
  Only a confirmed deletion with consistent observations can imply absence
  or recreation. Both app views call the same ownership decision over
  32 combinations of coverage, subtree completeness, age, matches and
  management status, and three registry results. Paths outside the
  chosen scope and unknown app registrations remain uncertain.
- The incremental index model compares directory accounting to a fresh
  sum over twelve snapshots. Two direct sizes combine with an absent,
  small, large, replaced, shared or unreadable child. Twenty actions cover
  direct edits, child edits and lost batches followed by reconciliation.
  A broken refresh that reuses a stale child fails in two events. This
  models reported loss, not the completeness of real FSEvents delivery.

### Permanent actions and interrupted work

The [batch runner](src/cleanup/batch.blood) consumes a review exactly once.
The cleanup table crosses terminal and phrase faults, stale plan identity,
unsupported layouts, protected targets and repeated selections. The group
table crosses seven binary inputs representing overlap, operation mismatch,
device mismatch, eligibility, keeper overlap, wrong phrase and cloud mode.
The adapter invokes the actual selection, readiness and challenge functions.

The [journal model](proofs/permanent_tests.blood) follows a two-member item
through eight events. It distinguishes the completed prefix from the last
durable prefix. Crash and write failure terminate authority. The adapter
uses production consent, authorization, checkpoint and outcome functions.
An adapter that resumes after interruption must return a counterexample.
The separate 6,144-case table crosses path containment, device, descendant
protection, linkage, consent, eligibility, freshness, durable outcome,
action, the three prefix lengths, and two independent volume observations.
The adapter cannot infer deletion from an eviction, an incomplete prefix,
or an unavailable volume sample. The graph abstracts a single item.
[CLI tests](tests/test_permanent.py) cover group behavior and actual writes.
The [claim fixture](tests/test_entry.py) substitutes a racing rename in a
disposable build of the production C routine. It replaces the selected
name, removes a keeper and obstructs a return rename in separate cases.

The keeper adapter crosses identity, metadata, selection and per-copy
independence evidence. The provider adapter crosses ten evidence bits and
the request to execute. Both reject deliberately weakened versions.
The app model crosses six selection types, eight installation scenarios
and 32 combinations of registration, layout, management, activity and
cache evidence. Ignoring a second owner must fail conformance.

The models assume trustworthy OS metadata, locks and durable file replacement.
They do not verify Darwin, the binary parsers, external process visibility,
hardware persistence, Apple’s sync service or arbitrary background writers.
The local executor keeps the parent and entry open, claims a visible random
name exclusively, compares the inode again and removes only that entry.
An empty-directory operation cannot remove late arrivals. A failed return
rename or process loss may leave the recorded temporary name. No operation
resumes from the journal. Darwin has no single atomic comparison of the
entire reviewed tree, keeper and final unlink. A concurrent writer could
still interfere after the last lookup. Foundation eviction is URL-based
and also has a final race window. Third-party sync outside recognizable
locations or metadata may escape detection. Provider tests compile doubles
in a separate disposable package. No test contacts a live cloud account,
mounts a disk image, removes a user app or enables a real monitoring job.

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

The parallel inventory model varies two charged identities over three
branches in forward and reverse order. The production join must preserve
both totals or request ordered replay on overlap. The invalidation graph
uses two sibling paths with a shared prefix and considers child and parent
changes, both rename endpoints, identity changes and missing evidence.
The recomputation graph adds independent edits and a deletion, then
compares combined logical and allocated totals against direct arithmetic.

These finite models assume different live metadata produces a different
stamp. They do not prove collision resistance, APFS consistency, event
delivery, scheduler fairness or atomic snapshots of a changing filesystem.
[Leaf tests](tests/native/leaf_tests.blood) exercise the native guard even
without a notification. [Journal fixtures](tests/test_changes.py) exercise
retention, moves and failures. The stored cursor predates traversal. A
second replay after reuse can discard an in-flight result. A complete
bulk metadata pass remains necessary because historical events can
coalesce. Changed settings and unsafe file types bypass reuse. Each
index file is private, size limited to 128 MiB and replaced with a
same-directory rename. The checksum detects accidental damage. Cached
data is never a substitute for the live cleanup decision.

The directory join proof covers all 64 placements of two identities across
three branches. A single repeated identity must invalidate the result. A
fixture moves a completed folder beneath a later sibling during refresh
and checks that the previous offline cache survives.

The progressive allocation proof checks each prefix of all 24 completion
orders for four folders. Two share an inode, a third shares their data fork
and the last is independent. For stable observations it checks ownership by
name and conservation after each update and rerank.

[Worker and PTY fixtures](tests/test_usage_workers.py) exercise the real
scheduler under one deep branch. A test-only macOS library measures concurrent
metadata calls, checks each thread’s no-materialization policy and injects
mount and online-only attributes. It also slows one branch while a terminal
opens another, filters, marks, changes size metric, resizes and cancels.
Independent cases cover replacement, eviction and offline navigation.
The graph does not model task scheduling or concurrent filesystem changes.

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
Postconditions check consent, eligibility and identity on successful actions,
review scope and partial outcomes, journal bounds, stream deductions, cooldown
and the minimum evidence for a projection. Missing consent, protected items,
stale plans and inconsistent readings remain normal inputs. Explicit checks
handle them. Contracts check executed paths and successful returns. They
cannot validate external observations or establish behavior on unexecuted
paths. Keep the independent finite models and integration tests.

## Local 3.0 verification

Run the entire suite against disposable locations. Use `blood check`,
`blood lint src/ tests/native/ proofs/`, `blood build`, both uncached
native test profiles, the proof gate, `python3 tests/contracts.py` and
`python3 -m unittest discover -s tests -v`. The macOS tests require tmux
and a user login session for isolated launch agents.

On this Apple silicon Mac, five-run medians over 12,020 files were 0.267 s
for the earlier snapshot format, 0.231 s for usage JSON, 0.260 s for general inventory
and 0.016 s for comparison with the oldest retained scan. A separate
50,000-file run added 4,096 clones and reached the first terminal view in
0.186 s. Ten seconds of churn produced 8,000 writes and six batches.
These measurements describe the local fixtures only.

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
