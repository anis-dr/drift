This is a Blood package (`package.blood` + `.blood` files).
Run `blood guide` for syntax and laws, `blood guide std` for typed stdlib
signatures, and `blood guide list` for all topics.

Run `mise run setup` once in a new clone or worktree, after `mise trust`. Run
`mise run check` and `mise run test` after edits. Both auto-sync disk. `test`
runs only the [tests that your changes affect](VERIFICATION.md#tests-while-you-work)
and is never evidence for a push, merge or release.
`mise tasks` lists the rest, and [README](README.md#tasks) has examples.

## Read before you change

These documents hold mandatory rules, not background.

| Before you change | Read |
| --- | --- |
| What may be removed, kept, excluded or matched, a Clean job, an Optimize task or an exit status | [Cleanup decisions](docs/agents/cleanup-decisions.md) |
| A test, mutant, fuzz case, saved screen or budget | [Tests, mutants and fixtures](docs/agents/testing.md) |
| A proof, a registered name, a count or the release gate | [Verification](VERIFICATION.md) |

## Required verification

Keep production code under `src/`, native tests and fixtures in
`tests/native/`, finite models and conformance adapters in `proofs/`, and
Python CLI tests and helpers in `tests/`. The benchmark of the
[workflow budgets](docs/agents/workflow-budgets.md) is a package of its own in
`tools/budgets/`, the
[audit of the tests](VERIFICATION.md#which-tests-notice-which-mistake) is in
`tools/audit/`, the release program is in
`tools/release/`, and the gates with the registry of all checks are in `tools/gate/`. Use `*_tests.blood` in
`namespace drift` so private functions stay private and builds skip tests.
Use only disposable roots, isolated HOME and DRIFT_STATE_DIR, synthetic
mounts and provider doubles. Never test on user data or a live cloud account.

Preserve these invariants for fixed input, options, permissions and time.
Update the linked [coverage matrix](VERIFICATION.md#coverage-matrix),
independent model, production adapter and regression cases together when a
decision changes.

| Rule | Required coverage |
| --- | --- |
| Order-independent final results | Worker joins, optimized delivery, terminal focus, 1/2/4/8 workers |
| Equivalent traversal | Serial, parallel, bulk, per-entry, actual ordered replay and combined roots |
| Logical and allocated accounting | Sparse files, aliases, links, clones, selected subsets and cross-root ownership |
| One location per byte | Rankings at every depth, metric and period, links and clones, residuals, 1/2/4/8 workers |
| Growth only between finished scans | Unreadable places, moves, unlisted sizes, retention, damaged and overlapping saves, `--no-history`, scope |
| Honest coverage | Depth 96/97, permissions, placeholders, mounts, churn and cancellation |
| Stable classification | Detection, Git evidence and canonical package fingerprints |
| Names only from evidence | Listings and lookalikes in any order, nesting, package stores, home folders, Git metadata |
| Explicit scoped cleanup | Eligibility, exact consent, expiry, locked live checks, intent, identity and keeper |
| Caches and logs only | Named jobs before other apps, reserved folders, kept apps, databases and personal names at any depth, container metadata, owner programs, `--kind junk` parity |
| No answer is not an answer | Unreadable folders and settings, process and open-file failures, tool errors, exit 2 and `unknown` |
| Shared policy | Text, JSON, terminal preview, refusal, interruption and final outcomes |

Trace cleanup, purge, provider and receipt decisions from preview through
confirmation, locked revalidation, durable intent, identity checks and
the final unlink or provider call. Use the production decision in the
CLI and proof adapter. Keep `requires` for actual caller obligations and
`ensures` for guarantees. Handle refusals on ordinary control paths.
Run `python3 tests/contracts.py` when changing contract enforcement.

Keep one decision for each cleanup rule and call it everywhere. Never add a
second check beside it. Treat an unknown answer as a refusal.
[Cleanup decisions](docs/agents/cleanup-decisions.md) names each one.

When a cleanup decision changes, change its mutant in
`tools/gate/src/mutants.blood` too, and add one for a new rule. Pin the assertion
with its values, or the exact counterexample, from a run that you have read.
Never accept a compile error, time limit, trap or another failure as caught.

## Checks before a merge, after it and for a release

Before a merge, a pull request needs the `Required checks` of CI, the
[tests of what it changes](VERIFICATION.md#before-a-merge) and a code review.
It never waits for integration tests or the full gate.

After merges that change the program, run `scripts/verify-integration` on the
local Mac, never on a hosted one. It tests `main` as it is on GitHub, so one
run covers all merges before it. Other work and merges continue meanwhile. If
it fails, [follow it up](VERIFICATION.md#when-a-run-fails).

Run the full gate, `scripts/verify-release`, only for a release, and release only
through `scripts/release`. See [Cut a release](VERIFICATION.md#cut-a-release).

The pre-push hook runs `scripts/verify-push` for each distinct outgoing branch
tip, skipping deletions. Pull request and `main` CI run `scripts/verify-linux`.
Never take the proof of commits on real files out of the push check.
Neither starts the program. See [What runs when](VERIFICATION.md#what-runs-when).

The full gate includes:

- `scripts/verify-proofs`, which runs every named proof and native test uncached
- a new release build
- the seeded 2,048-tree differential matrix
- mandatory end-to-end cases
- `scripts/verify-mutations`, which breaks one decision at a time

The gate requires the exact numbers in
[Current counts](VERIFICATION.md#current-counts).

Require exact exploration and conformance with `.Proved` for every
positive graph. Preserve counterexamples for broken consent, stale rules,
lost keepers, provider and app evidence, depth gaps, misplaced charges and
unsorted signatures. In the full gate, never replace these checks with filters, cached
verdicts, sampling, search budgets, skips or unknown results. Only the push
check may reuse a verdict of Blood. Register
new names deliberately and document graph sizes, assumptions and gaps.

## Agent skills

### Issue tracker

Track Drift specs and work in GitHub Issues. See [Issue tracker](docs/agents/issue-tracker.md).

### Triage labels

Use the five standard triage labels. See [Triage labels](docs/agents/triage-labels.md).

### Domain docs

Drift uses a single context with one glossary and one decision log. See [Domain docs](docs/agents/domain.md).
