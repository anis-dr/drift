This is a Blood package (`package.blood` + `.blood` files).
Run `blood guide` for syntax and laws, `blood guide std` for typed stdlib
signatures, and `blood guide list` for all topics. Run `blood check` and
`blood test --timeout 180` after edits. Both auto-sync disk. One proof works
on thousands of real files and needs more than the default 30 seconds.

## Required verification

Keep production code under `src/`, native tests and fixtures in
`tests/native/`, finite models and conformance adapters in `proofs/`, and
Python CLI tests and helpers in `tests/`. Use `*_tests.blood` in
`namespace drift` so private functions stay private and builds skip tests.
Use only disposable roots, isolated HOME and DRIFT_STATE_DIR, synthetic
mounts and provider doubles. Never test on user data or a live cloud account.

Preserve these invariants for fixed input, options, permissions and time.
Update the linked [coverage matrix](VERIFICATION.md), independent model,
production adapter and regression cases together when a decision changes.

| Rule | Required coverage |
| --- | --- |
| Order-independent final results | Worker joins, optimized delivery, terminal focus, 1/2/4/8 workers |
| Equivalent traversal | Serial, parallel, bulk, per-entry, actual ordered replay and combined roots |
| Logical and allocated accounting | Sparse files, aliases, links, clones, selected subsets and cross-root ownership |
| Honest coverage | Depth 96/97, permissions, placeholders, mounts, churn and cancellation |
| Stable classification | Detection, Git evidence and canonical package fingerprints |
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

Keep one decision for each cleanup rule and call it everywhere:
`cache_refusal` for caches and system files, `meets` for any comparison of a
target with a location that must stay, `excluded_by_user` for saved
exclusions, `review_current` for expiry, `still_idle` right before a removal
and `outcome_code` for the exit status. Never add a second check beside them.
Never compare two paths as text to decide that something may go. Build both
with `place_of`, and treat an unknown answer as a refusal.
Saved exclusions have one format: `job:ID`, `task:ID` or `path:LOCATION`, with
IDs of the current catalog. `read_preferences` checks it for every command.
The user wants no backward compatibility here. When a job is renamed or
removed, its old ID becomes invalid. Do not add an alias, a migration, a list
of retired jobs or a default for unknown entries. Anything invalid stops the
command with an error that names it, before any action and again under the
lock. Never skip such a rule and never rewrite the user's file.
Clean takes caches and logs of apps that it does not know by default. The
user chose this over a list of named apps only. It works by exclusion and has
four jobs in `other_jobs`, whose shapes `other_pattern` fixes: whole folders
in `~/Library/Caches` and `~/Library/Logs`, and web engine caches and finished
crash reports in `~/Library/Application Support`. A job that takes part of an
app's folder needs a `scope`, and the preview may promise nothing else.
Never widen them to a whole support folder,
containers, temporary folders or the home folder. A named job always wins and
reserves the app's folder. Its owners, age and exclusion also hold for the
app's other caches (`related_jobs`). Do not skip an app because no rule names
it. When a folder can hold more than a cache, add it to `kept_apps`, or its
file names to `unknown_app_name`, with a test. The preview must name every
such app before the question.
Add a named job only as an exact place with its owner programs, never with a
pattern for all apps. A folder where a
tool installs programs and runs them belongs in `installed_places`, not in the
catalog. Optimize
only reports on databases, window states, routes, periodic scripts and
download history.

Program tests see the real processes of this account. Use apps that are not
running for positive cases, and pass process evidence through the production
checks. Native tests can provide a layer for `ActivityInfo`, the clock or the
file system instead, as in `tests/native/effects_tests.blood`. Only
`LiveActivity` calls macOS. Never add a switch for tests to the program.

When a cleanup decision changes, change its mutant in
`scripts/verify-mutations` too, and add one for a new rule. Pin the assertion
with its values, or the exact counterexample, from a run that you have read.
Never accept a compile error, time limit, trap or another failure as caught.
Give generated tests a fixed seed and an oracle that shares no code with
production. Add every input that ever failed to `tests/fuzz_corpus.json`.

To fail, stop or hold the release binary at one step, use the rules of
`tests/edges.py`. Order processes with its pauses, never with a delay, and give
every terminal session a limit. When a screen changes on purpose, run
`python3 tests/test_screens.py --write` and read the difference in
`tests/screens` like code. Change a budget in `tests/test_performance.py` only
with new figures and a reason.

The pre-push hook runs `scripts/verify-push` for each distinct outgoing branch
tip, skipping deletions. Pull request and `main` CI run `scripts/verify-linux`.
Never take the proof of commits on real files out of the push check.
Both leave work out, see [What runs when](VERIFICATION.md#push-and-pull-request-checks).
Merge only after `scripts/ready-to-merge NUMBER` says that the pull request is
ready. Run the full gate, `scripts/verify-release`, on a Mac before every
release. Before a merge it is optional. It
includes `scripts/verify-proofs` (49 uncached named proofs and 79 native
tests), a new release build, the seeded 2,048-tree differential matrix,
mandatory end-to-end cases and `scripts/verify-mutations` (40 broken
decisions). Require exact exploration and conformance with `.Proved` for every
positive graph. Preserve counterexamples for broken consent, stale rules,
lost keepers, provider and app evidence, depth gaps, misplaced charges and
unsorted signatures. In the full gate, never replace these checks with filters, cached
verdicts, sampling, search budgets, skips or unknown results. Only the push
check may reuse a verdict of Blood. Register
new names deliberately and document graph sizes, assumptions and gaps.
