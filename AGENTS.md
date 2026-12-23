This is a Blood package (`package.blood` + `.blood` files).
Run `blood guide` for syntax and laws, `blood guide std` for typed stdlib
signatures, and `blood guide list` for all topics. Run `blood check` and
`blood test` after edits. Both auto-sync disk.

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
| Shared policy | Text, JSON, terminal preview, refusal, interruption and final outcomes |

Trace cleanup, purge, provider and receipt decisions from preview through
confirmation, locked revalidation, durable intent, identity checks and
the final unlink or provider call. Use the production decision in the
CLI and proof adapter. Keep `requires` for actual caller obligations and
`ensures` for guarantees. Handle refusals on ordinary control paths.
Run `python3 tests/contracts.py` when changing contract enforcement.

Run `scripts/verify-release` before every branch push. The hook checks each
distinct outgoing branch tip, skipping deletions. macOS CI runs the same
gate on pushes and pull requests. It
includes `scripts/verify-proofs` (40 uncached named checks), a new release
build, the seeded 2,048-tree differential matrix and mandatory end-to-end
cases. Require exact exploration and conformance with `.Proved` for every
positive graph. Preserve counterexamples for broken consent, stale rules,
lost keepers, provider and app evidence, depth gaps, misplaced charges and
unsorted signatures. Never replace these checks with filters, cached
verdicts, sampling, search budgets, skips or unknown results. Register
new names deliberately and document graph sizes, assumptions and gaps.
